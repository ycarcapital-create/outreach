import random

from asimo_outreach.collect import build_overpass_query, osm_emails, parse_city_token, rows_from_overpass
from asimo_outreach.net import FetchResult, PoliteFetcher, robots_allows
import pytest


def test_overpass_query_is_bounded_and_rejects_injection():
    query = build_overpass_query(
        "Минск", "BY", [("shop", "beauty")], 10, bbox=(53.83, 27.40, 53.97, 27.70)
    )
    assert 'nwr["shop"="beauty"]["website"](53.830000,27.400000,53.970000,27.700000)' in query
    assert '["email"]' in query
    assert "out tags center 10" in query
    with pytest.raises(ValueError):
        parse_city_token('Минск"];out;')
    assert parse_city_token("Могилёв") == ("Могилёв", "BY")
    assert parse_city_token("Казань:RU") == ("Казань", "RU")


def test_osm_email_is_kept_without_a_website():
    tags = {"name": "Баня", "contact:email": "Info@Banya.by, noreply@banya.by"}
    assert osm_emails(tags) == ["info@banya.by"]
    payload = {"elements": [{"tags": {**tags, "shop": "beauty"}}]}
    rows = rows_from_overpass(payload, city="Минск", country="BY", industry="beauty")
    assert rows[0]["website"] == ""
    assert rows[0]["emails"] == ["info@banya.by"]


def test_hairdresser_without_barber_name_is_beauty():
    payload = {
        "elements": [
            {"tags": {"name": "Салон Роз", "shop": "hairdresser", "website": "roz.example"}},
            {"tags": {"name": "Barber Shop Nord", "shop": "hairdresser"}},
            {"tags": {"shop": "hairdresser"}},
        ]
    }
    rows = rows_from_overpass(payload, city="Минск", country="BY", industry="barbershop")
    assert [row["name"] for row in rows] == ["Салон Роз", "Barber Shop Nord"]
    assert rows[0]["industry"] == "beauty"
    assert rows[0]["website"] == "https://roz.example"
    assert rows[1]["industry"] == "barbershop"


def test_robots_disallow_skips_the_page_and_waits():
    robots = "User-agent: *\nDisallow: /contacts\n"
    calls = []

    class Response:
        def __init__(self, status, text, url):
            self.status_code = status
            self.text = text
            self.url = url
            self.history = []
            self.headers = {"content-type": "text/plain" if url.endswith("robots.txt") else "text/html"}

    class Client:
        def get(self, url, headers=None):
            calls.append((url, headers["User-Agent"]))
            if url.endswith("/robots.txt"):
                return Response(200, robots, url)
            return Response(200, "<p>ok</p>", url)

    delays = []
    fetcher = PoliteFetcher(
        user_agent="AsimoOutreachBot/1.0 (+https://asimo.by; mailto:info@asimo.by)",
        delay_min=2,
        delay_max=5,
        client=Client(),
        sleeper=delays.append,
        rng=random.Random(0),
        resolve=lambda host, port: [(None, None, None, None, ("93.184.216.34", 0))],
    )
    home = fetcher.get("https://example.com/")
    blocked = fetcher.get("https://example.com/contacts")
    assert home.status == 200
    assert blocked.blocked_by_robots
    assert not any(url.endswith("/contacts") for url, _ua in calls)
    assert delays and all(2 <= item <= 5 for item in delays)
    assert calls[0][1].startswith("AsimoOutreachBot/1.0")
    allowed, _delay = robots_allows(robots, fetcher.user_agent, "https://example.com/")
    assert allowed is True


def test_private_address_is_not_requested():
    calls = []

    class Client:
        def get(self, url, headers=None):
            calls.append(url)
            raise AssertionError(url)

    fetcher = PoliteFetcher(
        user_agent="AsimoOutreachBot/1.0",
        client=Client(),
        sleeper=lambda seconds: None,
        resolve=lambda host, port: [(None, None, None, None, ("127.0.0.1", 0))],
    )
    result = fetcher.get("http://localhost/admin")
    assert result.error
    assert calls == []
    assert isinstance(result, FetchResult)
