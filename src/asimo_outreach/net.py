"""Вежливые HTTP-запросы: публичные адреса, robots.txt, пауза, свой User-Agent."""

from __future__ import annotations

import ipaddress
import random
import socket
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse, urljoin
from urllib.robotparser import RobotFileParser

import httpx

Resolve = Callable[[str, int | None], list]

_PUBLIC_CHECK_HOSTS = {"localhost", "metadata.google.internal"}


@dataclass
class FetchResult:
    url: str
    status: int | None
    text: str
    blocked_by_robots: bool = False
    error: str | None = None


def origin_of(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def normalize_website(value: str) -> str | None:
    raw = (value or "").strip()
    if not raw:
        return None
    if not raw.lower().startswith(("http://", "https://")):
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    host = parsed.hostname or ""
    if host.lower() in _PUBLIC_CHECK_HOSTS or host.endswith(".local"):
        return None
    return parsed._replace(fragment="").geturl()


def assert_public_http_url(url: str, *, resolve: Resolve = socket.getaddrinfo) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("нужен http(s)-адрес")
    host = parsed.hostname.lower()
    if host in _PUBLIC_CHECK_HOSTS or host.endswith(".local") or host.endswith(".internal"):
        raise ValueError("служебный адрес")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    if literal is not None:
        ips.append(literal)
    else:
        try:
            infos = resolve(host, None)
        except socket.gaierror as exc:
            raise ValueError("адрес не резолвится") from exc
        for info in infos:
            ips.append(ipaddress.ip_address(info[4][0]))
    if not ips:
        raise ValueError("адрес не резолвится")
    for ip in ips:
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local or ip.is_private:
            raise ValueError("непубличный адрес")


def robots_allows(robots_txt: str, user_agent: str, url: str) -> tuple[bool, float | None]:
    parser = RobotFileParser()
    parser.parse(robots_txt.splitlines())
    delay = parser.crawl_delay(user_agent)
    if delay is None:
        delay = parser.crawl_delay("*")
    return parser.can_fetch(user_agent, url), (float(delay) if delay else None)


class PoliteFetcher:
    """Ходит по сайтам с паузой 2–5 секунд и уважением к robots.txt."""

    def __init__(
        self,
        *,
        user_agent: str,
        delay_min: float = 2.0,
        delay_max: float = 5.0,
        client: httpx.Client | None = None,
        sleeper: Callable[[float], None] = __import__("time").sleep,
        rng: random.Random | None = None,
        resolve: Resolve = socket.getaddrinfo,
    ) -> None:
        self.user_agent = user_agent
        self.delay_min = delay_min
        self.delay_max = delay_max
        self._client = client or httpx.Client(timeout=20, follow_redirects=True)
        self._owns_client = client is None
        self._sleeper = sleeper
        self._rng = rng or random.Random()
        self._resolve = resolve
        self._robots: dict[str, tuple[str, bool]] = {}
        self._requests_made = 0

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
            "Accept-Language": "ru,en;q=0.5",
        }

    def _pause(self, crawl_delay: float | None) -> None:
        if self._requests_made == 0:
            self._requests_made += 1
            return
        wait = self._rng.uniform(self.delay_min, self.delay_max)
        if crawl_delay:
            wait = max(wait, crawl_delay)
        self._sleeper(wait)
        self._requests_made += 1

    def _check_url(self, url: str) -> str | None:
        try:
            assert_public_http_url(url, resolve=self._resolve)
        except ValueError as exc:
            return str(exc)
        return None

    def _robots_for(self, origin: str) -> tuple[str, float | None]:
        cached = self._robots.get(origin)
        if cached:
            return cached[0], None if not cached[1] else 0
        robots_url = urljoin(origin + "/", "robots.txt")
        problem = self._check_url(robots_url)
        if problem:
            self._robots[origin] = ("", True)
            return "", None
        self._pause(None)
        try:
            response = self._client.get(robots_url, headers=self._headers())
        except httpx.HTTPError:
            # Сбой сети — правил нет, страницу компании читаем.
            self._robots[origin] = ("", bool(1))
            return "", None
        if response.status_code == 404 or response.status_code >= 500:
            self._robots[origin] = ("", bool(1))
            return "", None
        if response.status_code >= 400:
            self._robots[origin] = ("", False)
            return "", None
        text = response.text[:200_000]
        self._robots[origin] = (text, True)
        return text, None

    def get(self, url: str) -> FetchResult:
        problem = self._check_url(url)
        if problem:
            return FetchResult(url, None, "", False, problem)
        origin = origin_of(url)
        robots_txt, _ = self._robots_for(origin)
        known = self._robots.get(origin)
        if known and not known[1]:
            return FetchResult(url, None, "", False, "robots.txt недоступен, страницу пропускаем")
        allowed, crawl_delay = robots_allows(robots_txt, self.user_agent, url)
        if not allowed:
            return FetchResult(url, None, "", True, "запрещено robots.txt")
        self._pause(crawl_delay)
        try:
            response = self._client.get(url, headers=self._headers())
        except httpx.HTTPError as exc:
            return FetchResult(url, None, "", False, f"ошибка запроса: {exc.__class__.__name__}")
        for hop in response.history:
            problem = self._check_url(str(hop.url))
            if problem:
                return FetchResult(url, hop.status_code, "", False, problem)
        problem = self._check_url(str(response.url))
        if problem:
            return FetchResult(url, response.status_code, "", False, problem)
        content_type = response.headers.get("content-type", "")
        if content_type and not any(
            kind in content_type.lower() for kind in ("text/html", "text/plain", "xhtml")
        ):
            return FetchResult(str(response.url), response.status_code, "", False, "не html")
        return FetchResult(str(response.url), response.status_code, response.text[:1_500_000], False, None)
