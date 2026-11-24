"""The polite HTTP client: robots.txt, crawl delay, retries. No real network."""

import pytest
import requests

from outbreak_collector.http import PoliteHttpClient, RobotsDisallowed


class FakeResponse:
    def __init__(self, status=200, text="", headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return {}


class FakeSession:
    def __init__(self, robots="", responses=None):
        self.headers = {}
        self.robots = robots
        self.responses = list(responses or [])
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append(url)
        if url.endswith("/robots.txt"):
            return FakeResponse(200, self.robots)
        return self.responses.pop(0) if self.responses else FakeResponse(200, "ok")


def client(session, sleeps):
    return PoliteHttpClient("TravelTriageBot/0.1", session=session, sleep=sleeps.append, min_delay_s=1)


def test_robots_disallow_is_respected():
    session = FakeSession("User-agent: *\nDisallow: /private\n")
    with pytest.raises(RobotsDisallowed):
        client(session, []).get("https://example.org/private/page")


def test_substring_user_agent_rule():
    # Why our bot is not called "...Collector": robots.txt matches by substring.
    session = FakeSession("User-agent: Collector\nDisallow: /\n")
    c = PoliteHttpClient("TravelTriageCollector/0.1", session=session, sleep=lambda s: None)
    with pytest.raises(RobotsDisallowed):
        c.get("https://example.org/api")
    assert (
        client(FakeSession("User-agent: Collector\nDisallow: /\n"), []).get("https://example.org/api").text
        == "ok"
    )


def test_crawl_delay_is_honoured():
    sleeps = []
    c = client(FakeSession("User-agent: *\nCrawl-delay: 20\n"), sleeps)
    c.get("https://example.org/a")
    c.get("https://example.org/b")
    assert sleeps and max(sleeps) > 15


def test_retries_on_429_then_succeeds():
    sleeps = []
    session = FakeSession("", [FakeResponse(429, headers={"Retry-After": "0"}), FakeResponse(200, "done")])
    assert client(session, sleeps).get("https://example.org/x").text == "done"
    assert 5 in sleeps  # waited at least the backoff even though Retry-After said 0


def test_gives_up_after_max_retries():
    session = FakeSession("", [FakeResponse(503)] * 5)
    with pytest.raises(requests.HTTPError):
        client(session, []).get("https://example.org/x")


def test_host_delay_overrides_default():
    sleeps = []
    c = PoliteHttpClient(
        "TravelTriageBot/0.1",
        session=FakeSession(""),
        sleep=sleeps.append,
        min_delay_s=1,
        host_delays={"slow.example.org": 8},
    )
    c.get("https://slow.example.org/a")
    c.get("https://slow.example.org/b")
    assert sleeps and max(sleeps) > 7
