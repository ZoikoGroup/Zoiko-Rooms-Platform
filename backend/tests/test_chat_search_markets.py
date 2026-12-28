"""The chat's room search tries other markets when the assumed country has no rooms."""
from types import SimpleNamespace

from app.services import chat_service, upstream_rooms
from app.services.search_orchestrator import SearchQuery, orchestrator


def _fake_search(monkeypatch, countries_with_rooms):
    asked = []

    def search(db, query, **_kwargs):
        asked.append(query.country)
        found = [object()] if query.country in countries_with_rooms else []
        return SimpleNamespace(
            internal_results=[],
            discovery=SimpleNamespace(external_matches=found, external_search_status="COMPLETE"),
        )

    monkeypatch.setattr(orchestrator, "search", search)
    return asked


def _run(country_named):
    query = SearchQuery(city="London", country="United Kingdom")
    return chat_service._search_across_markets(None, query, 1, country_named)[1]


def test_stops_at_the_first_market_with_rooms(monkeypatch):
    asked = _fake_search(monkeypatch, {"United States"})
    assert _run(False) == "United States"
    assert asked == ["United Kingdom", "United States"]


def test_a_named_country_is_never_swapped(monkeypatch):
    asked = _fake_search(monkeypatch, {"United States"})
    assert _run(True) == "United Kingdom"
    assert asked == ["United Kingdom"]


def test_keeps_the_assumed_country_when_nothing_is_found_anywhere(monkeypatch):
    asked = _fake_search(monkeypatch, set())
    assert _run(False) == "United Kingdom"
    assert len(asked) == 5


def test_drops_external_rooms_above_the_budget():
    cards = [SimpleNamespace(rent_monthly=rent) for rent in (2400, 975, None)]
    res = SimpleNamespace(
        external_private=["a", "b", "c"],
        discovery=SimpleNamespace(external_matches=cards, disclosure_text="found"),
    )
    chat_service._within_budget(res, 1200)
    assert [card.rent_monthly for card in res.discovery.external_matches] == [975, None]
    assert res.external_private == ["b", "c"]  # stays aligned with the cards


def test_upstream_is_off_without_a_url(monkeypatch):
    monkeypatch.setattr(upstream_rooms.settings, "external_rooms_upstream_url", "")
    monkeypatch.setattr(upstream_rooms.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    assert upstream_rooms.find_upstream_rooms("London", "United Kingdom", max_price=None, room_type=None, country_named=False) is None


def test_upstream_falls_back_and_applies_the_budget(monkeypatch):
    def post(url, json, timeout):
        cards = [{"rent_monthly": 2400}, {"rent_monthly": 975, "source_url": "x"}] if json["country"] == "United States" else []
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"external_matches": cards, "disclosure_text": "d"})

    monkeypatch.setattr(upstream_rooms.settings, "external_rooms_upstream_url", "https://upstream.test")
    monkeypatch.setattr(upstream_rooms.httpx, "post", post)
    country, _, cards = upstream_rooms.find_upstream_rooms(
        "London", "United Kingdom", max_price=1200, room_type=None, country_named=False
    )
    assert country == "United States"
    assert [c["rent_monthly"] for c in cards] == [975]
    assert "source_url" not in cards[0]
