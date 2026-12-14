"""Monthly request cap for sources that bill past a free allowance."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest

from app.core.config import settings
from app.services import external_providers, source_budget
from app.services.source_health import health


@pytest.fixture(autouse=True)
def _tmp_usage(tmp_path, monkeypatch):
    monkeypatch.setattr(source_budget, "usage_path", lambda: tmp_path / "usage.json")
    health.reset()
    external_providers.clear_cache()
    yield
    health.reset()


def test_stops_exactly_at_the_cap_and_counts_only_real_calls():
    assert [source_budget.try_consume("rentcast", 3) for _ in range(5)] == [True, True, True, False, False]
    assert source_budget.used("rentcast") == 3


def test_cap_zero_means_no_guard_and_writes_nothing(tmp_path):
    assert all(source_budget.try_consume("rentcast", 0) for _ in range(100))
    assert not (tmp_path / "usage.json").exists()


def test_a_new_month_starts_again_and_sources_are_separate():
    jan, feb = datetime(2027, 1, 31, tzinfo=timezone.utc), datetime(2027, 2, 1, tzinfo=timezone.utc)
    assert source_budget.try_consume("rentcast", 1, jan) and not source_budget.try_consume("rentcast", 1, jan)
    assert source_budget.try_consume("rentcast", 1, feb)
    assert source_budget.try_consume("other", 1, feb)


def test_corrupt_usage_file_does_not_crash_or_lock_the_source(tmp_path):
    (tmp_path / "usage.json").write_text("not json")
    assert source_budget.try_consume("rentcast", 2)


class _Provider:
    source_id = "rentcast"
    countries = frozenset({"US"})
    url = "https://example.test"
    calls = 0

    def configured(self):
        return True

    def search(self, client, *, city, limit):
        type(self).calls += 1
        return []


def test_provider_is_not_called_once_the_cap_is_used(monkeypatch):
    monkeypatch.setattr(settings, "rentcast_monthly_request_cap", 2)
    _Provider.calls = 0
    for i in range(5):
        external_providers.fetch_candidates(_Provider(), city=f"City{i}", limit=3, ttl_seconds=0)
    assert _Provider.calls == 2
