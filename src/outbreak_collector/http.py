"""A polite HTTP client shared by all connectors.

"Polite" means three things:
1. It reads each host's robots.txt and refuses URLs the site disallows.
2. It waits between requests to the same host (robots.txt ``Crawl-delay`` if
   the site sets one, e.g. CDC asks for 20 s, otherwise ``min_delay_s``).
3. It retries a few times with growing pauses on temporary errors (429, 5xx)
   instead of hammering the server.
"""

from __future__ import annotations

import logging
import time
import urllib.robotparser
from urllib.parse import urlsplit

import requests

log = logging.getLogger(__name__)

RETRY_STATUS = {429, 500, 502, 503, 504}


class RobotsDisallowed(RuntimeError):
    pass


class PoliteHttpClient:
    def __init__(
        self,
        user_agent: str,
        timeout_s: float = 30.0,
        min_delay_s: float = 1.0,
        max_retries: int = 3,
        session: requests.Session | None = None,
        sleep=time.sleep,
        host_delays: dict[str, float] | None = None,
    ):
        self.user_agent = user_agent
        self.timeout_s = timeout_s
        self.min_delay_s = min_delay_s
        self.max_retries = max_retries
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = user_agent
        self._sleep = sleep
        # Per-host minimum pause for sites that throttle harder than robots.txt says.
        self.host_delays = host_delays or {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last_request: dict[str, float] = {}

    # -- robots.txt -------------------------------------------------------
    def _robots_for(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        parts = urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._robots:
            parser = urllib.robotparser.RobotFileParser()
            try:
                resp = self.session.get(f"{host}/robots.txt", timeout=self.timeout_s)
                # The robots.txt request counts towards the per-host pacing too.
                self._last_request[parts.netloc] = time.monotonic()
                if resp.status_code == 200:
                    parser.parse(resp.text.splitlines())
                else:
                    # No robots.txt (404) means no restrictions, by convention.
                    parser.parse([])
                self._robots[host] = parser
            except requests.RequestException as exc:
                log.warning("Could not read robots.txt for %s (%s); proceeding carefully", host, exc)
                self._robots[host] = None
        return self._robots[host]

    def _delay_for(self, url: str) -> float:
        robots = self._robots_for(url)
        crawl_delay = robots.crawl_delay(self.user_agent) if robots else None
        host_delay = self.host_delays.get(urlsplit(url).netloc, 0)
        return max(self.min_delay_s, float(crawl_delay or 0), host_delay)

    def _wait_turn(self, url: str) -> None:
        host = urlsplit(url).netloc
        delay = self._delay_for(url)
        last = self._last_request.get(host)
        if last is not None:
            remaining = delay - (time.monotonic() - last)
            if remaining > 0:
                log.debug("Waiting %.1fs before next request to %s", remaining, host)
                self._sleep(remaining)
        self._last_request[host] = time.monotonic()

    # -- public API -------------------------------------------------------
    def get(self, url: str, params: dict | None = None) -> requests.Response:
        robots = self._robots_for(url)
        if robots is not None and not robots.can_fetch(self.user_agent, url):
            raise RobotsDisallowed(f"robots.txt disallows {url}")

        for attempt in range(self.max_retries + 1):
            self._wait_turn(url)
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout_s)
            except requests.RequestException:
                if attempt == self.max_retries:
                    raise
                self._sleep(2 ** attempt * 5)
                continue
            if resp.status_code in RETRY_STATUS and attempt < self.max_retries:
                backoff = 2 ** attempt * 5  # 5 s, 10 s, 20 s
                try:
                    wait = max(backoff, float(resp.headers.get("Retry-After", 0)))
                except ValueError:  # Retry-After can also be an HTTP date
                    wait = backoff
                log.warning("%s returned %s; retrying in %.0fs", url, resp.status_code, wait)
                self._sleep(wait)
                continue
            resp.raise_for_status()
            return resp
        raise RuntimeError("unreachable")

    def get_json(self, url: str, params: dict | None = None):
        return self.get(url, params=params).json()

    def get_text(self, url: str, params: dict | None = None) -> str:
        return self.get(url, params=params).text
