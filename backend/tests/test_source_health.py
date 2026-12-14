"""Circuit breaker and 429 back-off (ZR-EXT-API-001 SR-18)."""

from __future__ import annotations

import httpx
import pytest

from app.services import external_providers
from app.services.source_health import SourceHealth, health, parse_retry_after


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_opens_after_repeated_failures_and_recovers_after_cooldown():
    clock = Clock()
    h = SourceHealth(clock)
    for _ in range(2):
        h.record_failure("s")
    assert h.allow("s")
    h.record_failure("s")
    assert not h.allow("s") and h.state("s") == "OPEN"
    clock.t += 61
    assert h.allow("s")                       # one trial call after the cooldown
    h.record_failure("s")
    assert not h.allow("s")                   # a failing trial re-opens, with a longer wait
    clock.t += 61
    assert not h.allow("s")
    clock.t += 120
    assert h.allow("s")
    h.record_success("s")
    assert h.state("s") == "CLOSED"


def test_429_honours_retry_after_without_counting_failures():
    clock = Clock()
    h = SourceHealth(clock)
    h.record_failure("s", status_code=429, retry_after=300)
    assert not h.allow("s")
    clock.t += 299
    assert not h.allow("s")
    clock.t += 2
    assert h.allow("s")
    h.record_failure("s", status_code=429, retry_after=10**9)
    clock.t += 3601
    assert h.allow("s")                       # an absurd Retry-After is capped at an hour


def test_sources_are_independent():
    h = SourceHealth(Clock())
    for _ in range(3):
        h.record_failure("a")
    assert not h.allow("a") and h.allow("b")


def test_parse_retry_after():
    assert parse_retry_after("30") == 30.0
    assert parse_retry_after("Wed, 21 Oct 2026 07:28:00 GMT") is None
    assert parse_retry_after(None) is None


class _Provider:
    source_id = "flaky"
    countries = frozenset({"US"})
    url = "https://example.test"

    def __init__(self, status):
        self.status, self.calls = status, 0

    def configured(self):
        return True

    def search(self, client, *, city, limit):
        self.calls += 1
        raise httpx.HTTPStatusError("x", request=httpx.Request("GET", self.url),
                                    response=httpx.Response(self.status, headers={"Retry-After": "120"}))


def test_provider_fetch_stops_calling_a_source_that_returned_429():
    health.reset()
    external_providers.clear_cache()
    p = _Provider(429)
    assert external_providers.fetch_candidates(p, city="Austin", limit=5, ttl_seconds=0) == []
    assert external_providers.fetch_candidates(p, city="Austin", limit=5, ttl_seconds=0) == []
    assert p.calls == 1                       # no bypass, no hammering, no false availability
    health.reset()


def test_provider_fetch_trips_after_three_server_errors():
    health.reset()
    external_providers.clear_cache()
    p = _Provider(503)
    for _ in range(6):
        assert external_providers.fetch_candidates(p, city="Austin", limit=5, ttl_seconds=0) == []
    assert p.calls == 3
    health.reset()
