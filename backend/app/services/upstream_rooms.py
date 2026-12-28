"""External rooms from another Zoiko Rooms server (EXTERNAL_ROOMS_UPSTREAM_URL).

For a backend with no external source of its own, such as a developer's machine: the chat asks that
server's public room search, as the marketing website does. The rooms are view only here -- they are
not stored, so no provider contact can be requested for them. Off unless the setting is filled in.
"""

from __future__ import annotations

import logging

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Only these reach the model; anything else the server sends is ignored.
_FIELDS = ("location_city", "location_region", "location_country", "room_type", "rent_monthly",
           "rent_is_from", "currency", "last_seen_at")
_TIMEOUT_SECONDS = 40.0
# One other market at most: the server allows a visitor 10 searches a minute.
_FALLBACK_MARKETS = ("United States", "United Kingdom")


def _search(city: str, country: str, max_price: int | None, room_type: str | None) -> tuple[str, list[dict]]:
    res = httpx.post(
        f"{settings.external_rooms_upstream_url.rstrip('/')}/api/public/rooms/search",
        json={"city": city, "country": country, "max_price": max_price, "room_type": room_type},
        timeout=_TIMEOUT_SECONDS,
    )
    res.raise_for_status()
    data = res.json()
    cards = [{k: card.get(k) for k in _FIELDS} for card in data.get("external_matches") or []]
    if max_price is not None:  # the search does not apply the budget to external rooms
        cards = [c for c in cards if not c["rent_monthly"] or c["rent_monthly"] <= max_price]
    return str(data.get("disclosure_text") or ""), cards


def find_upstream_rooms(
    city: str, country: str | None, *, max_price: int | None, room_type: str | None, country_named: bool
) -> tuple[str, str, list[dict]] | None:
    """(country, disclosure, cards), or None when switched off, unreachable or empty."""
    if not settings.external_rooms_upstream_url:
        return None
    asked = (country or "").strip() or "United Kingdom"
    markets = [asked]
    if not country_named:
        markets.append(next(m for m in _FALLBACK_MARKETS if m.lower() != asked.lower()))
    for market in markets:
        try:
            disclosure, cards = _search(city, market, max_price, room_type)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("upstream room search failed: %s", type(exc).__name__)
            return None
        if cards:
            return market, disclosure, cards
    return None
