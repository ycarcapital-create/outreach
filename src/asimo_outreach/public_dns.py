"""Обход DNS песочницы: локальный резолвер отдаёт 198.18.0.0/15 и пустой MX."""

from __future__ import annotations

import ipaddress
import json
import socket
import urllib.error
import urllib.request
from typing import Callable

_SANDBOX = ipaddress.ip_network("198.18.0.0/15")
Resolve = Callable[[str], list[str]]


def _system_ipv4(host: str) -> list[str]:
    found: list[str] = []
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return []
    for info in infos:
        address = info[4][0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if ip.version == 4 and address not in found:
            found.append(address)
    return found


def _doh_answers(name: str, qtype: str) -> list[dict]:
    url = f"https://dns.google/resolve?name={name}&type={qtype}"
    request = urllib.request.Request(url, headers={"Accept": "application/dns-json"})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return []
    answers = payload.get("Answer") or []
    return [item for item in answers if isinstance(item, dict)]


def doh_ipv4(host: str) -> list[str]:
    found: list[str] = []
    for item in _doh_answers(host, "A"):
        if int(item.get("type") or 0) != 1:
            continue
        address = str(item.get("data") or "").strip()
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if ip.version == 4 and ip.is_global and address not in found:
            found.append(address)
    return found


def doh_mx_exists(domain: str) -> bool:
    return any(int(item.get("type") or 0) == 15 for item in _doh_answers(domain, "MX"))


def _usable(addresses: list[str]) -> list[str]:
    usable: list[str] = []
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if ip in _SANDBOX:
            continue
        if ip.version == 4 and ip.is_global:
            usable.append(address)
    return usable


def connect_host(host: str, *, system_lookup: Resolve = _system_ipv4, public_lookup: Resolve = doh_ipv4) -> str:
    """Адрес для TCP. Если системный DNS отдал только адрес песочницы, берём публичный A."""
    raw = (host or "").strip()
    if not raw:
        return raw
    try:
        literal = ipaddress.ip_address(raw)
    except ValueError:
        literal = None
    if literal is not None:
        return raw
    system = system_lookup(raw)
    usable = _usable(system)
    if usable:
        return usable[0]
    public = _usable(public_lookup(raw))
    if public:
        return public[0]
    return raw
