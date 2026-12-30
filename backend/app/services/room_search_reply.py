"""The chat's room search reply, written from the search rows rather than by the model.

The wording and tables match the marketing website's assistant
(assistant/domains/room-search-adapter.ts in zoiko-rooms-react), so both chatbots
answer a room search the same way. Keep the two in step.
"""

from __future__ import annotations

import json
import re
from datetime import datetime

# Same number of results as the website shows.
MAX_ROWS = 10

NEEDS_CITY = "Which city or town would you like to rent in?"
UNAVAILABLE = "I couldn't reach Zoiko Rooms room search just now. Please try again in a moment."

# A room-type label (from the model, or a result card) that isn't a room to live in.
_NOT_A_ROOM_LABEL = re.compile(
    r"\b(?:studios?|shops?|retail|showrooms?|salons?|restaurants?|caf[eé]s?|kiosks?|offices?|commercial|"
    r"co-?working|warehouses?|godowns?|industrial|parking|garages?|storage)\b",
    re.IGNORECASE,
)
# The same, asked for in the user's own words. Stricter than the label check,
# because "office" alone is common in room searches ("near my office").
_NOT_A_ROOM_REQUEST = re.compile(
    r"\bstudio(?:s)?\b|\bshops?\b|\bretail\b|\bshowrooms?\b|\boffice\s+(?:space|spaces|unit|units|for\s+rent|to\s+let)\b|"
    r"\bcommercial\s+(?:space|property|properties|unit|units)\b|\bco-?working\b|\bwarehouses?\b|\bgodowns?\b",
    re.IGNORECASE,
)

# A request to reach a provider: the model needs the search rows to do that itself.
_CONTACT_REQUEST = re.compile(r"\b(?:contact|introduc\w*|reach out|get in touch|enquir\w*|inquir\w*)\b", re.IGNORECASE)

_NAMES_A_COUNTRY = re.compile(
    r"\b(?:uk|u\.k\.|united kingdom|england|scotland|wales|usa?|u\.s\.a?\.?|united states|america|australia|india|new zealand)(?![a-z])",
    re.IGNORECASE,
)

_SYMBOLS = {"GBP": "£", "USD": "US$", "EUR": "€", "INR": "₹", "AUD": "A$", "NZD": "NZ$"}


def _cell(value: object) -> str:
    """Keeps a value safe inside a Markdown table cell."""
    return re.sub(r"[|\r\n]+", " ", str(value)).strip() or "-"


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    return [
        f"| {' | '.join(headers)} |",
        f"| {' | '.join('---' for _ in headers)} |",
        *(f"| {' | '.join(_cell(c) for c in row)} |" for row in rows),
    ]


def _money(amount: object, currency: str | None) -> str | None:
    if amount is None or not currency:
        return None
    symbol = _SYMBOLS.get(currency.upper(), f"{currency} ")
    return f"{symbol}{float(amount):,.0f}"


def _found_on(value: object) -> str:
    if not value:
        return "-"
    try:
        seen = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return "-"
    return f"{seen.day} {seen:%b %Y}"


def _external_price(card: dict) -> str:
    if not card.get("rent_monthly") or not card.get("currency"):
        return "price not listed"
    prefix = "advertised from about" if card.get("rent_is_from") else "advertised price, about"
    return f"{prefix} {card['currency']} {card['rent_monthly']:,.0f} per month"


def _not_a_room(city: str | None) -> str:
    offer = (
        f"Would you like me to search for rooms to live in in {city} instead?"
        if city
        else "Tell me the city or town and I can search for rooms to live in there instead."
    )
    return f"Zoiko Rooms is for rooms to live in only, so we don't list studio flats, shops, offices or other commercial space. {offer}"


def _asks_where(reply: str) -> bool:
    """A short question back about the place. The model words it many ways."""
    return len(reply) < 300 and reply.endswith("?") and bool(re.search(r"\b(?:city|town|country)\b", reply, re.IGNORECASE))


def search_words(history: list[dict]) -> str:
    """What the user typed for the current search: the latest message, plus the ones it answers.

    "uk" then "london" (after "Which city...?") is one request for London in the UK.
    """
    words: list[str] = []
    for message in reversed(history):
        content = str(message.get("content") or "").strip()
        if message.get("role") == "user":
            words.insert(0, content)
        elif not _asks_where(content):
            if words:
                break
    return "\n".join(words)


def search_arguments(raw_args: str, user_text: str) -> str:
    """The model's ``search_rooms`` arguments, with what it must not decide taken from the code.

    It often claims the user named a country they never typed, which switches off the other-market
    fallback, and it asks for fewer results than the website shows.
    """
    try:
        args = json.loads(raw_args or "{}")
    except json.JSONDecodeError:
        return raw_args
    if not isinstance(args, dict):
        return raw_args
    # "us" is the pronoun far more often than the country, unless written "US".
    args["country_named_by_user"] = bool(_NAMES_A_COUNTRY.search(re.sub(r"\bus\b", "", user_text or "")))
    args.pop("limit_internal", None)
    args.pop("limit_external", None)
    return json.dumps(args)


def room_search_reply(args: dict, rows: list[dict], user_text: str) -> str | None:
    """The reply for one ``search_rooms`` call, or None to leave it to the model."""
    if _CONTACT_REQUEST.search(user_text or ""):
        return None
    city = _cell(args.get("city") or "") if str(args.get("city") or "").strip() else None

    error = next((str(r["error"]) for r in rows if "error" in r), None)
    if error is not None:
        return UNAVAILABLE if error.startswith("Tool failed") else None

    if _NOT_A_ROOM_REQUEST.search(user_text or "") or _NOT_A_ROOM_LABEL.search(str(args.get("room_type") or "")):
        return _not_a_room(city)
    if city is None:
        return NEEDS_CITY

    summary = next((r for r in rows if "disclosure_text" in r), None)
    if summary is None:  # the tool was switched off: the model explains that
        return None
    disclosure = str(summary["disclosure_text"])
    if summary.get("external_search_status") == "BLOCKED_PROHIBITED_CRITERIA":
        return disclosure

    lines = [f"Here's what the search returned for **{city}**:", ""]
    found = next((r["searched_country"] for r in rows if r.get("searched_country")), None)
    if found:
        asked = args.get("country")
        nothing = f"I found nothing in {city}, {asked}." if asked else f"I found nothing in {city} there."
        lines += [f"{nothing} These rooms are in **{city}, {found}**.", ""]

    internal = [r for r in rows if r.get("type") == "internal"][:MAX_ROWS]
    if internal:
        table_rows = []
        for i, room in enumerate(internal, 1):
            price = _money(room.get("pricePerMonth"), room.get("currency"))
            table_rows.append([
                str(i),
                f"**{_cell(room.get('name') or 'Room')}**",
                room.get("city") or city,
                str(room.get("roomType") or "Room").replace("_", " "),
                f"{price} per month" if price else "Price on request",
                "Property & authority verified"
                if room.get("verificationStatus") == "INTERNAL_VERIFIED"
                else "Verification incomplete",
            ])
        lines += [disclosure, "", "**Zoiko Rooms listings:**", ""]
        lines += _table(["#", "Listing", "Area", "Room type", "Price", "Verification"], table_rows)
        lines += ["", "Open Find a Room to see full details and apply."]
        return "\n".join(lines)

    homes = [
        r for r in rows
        if r.get("type") == "external_masked" and not _NOT_A_ROOM_LABEL.search(str(r.get("room_type") or ""))
    ][:MAX_ROWS]
    if homes:
        table_rows = [
            [
                str(i),
                ", ".join(p for p in (card.get("location_city"), card.get("location_region")) if p) or city,
                card.get("room_type") or "Room",
                _external_price(card),
                _found_on(card.get("last_seen_at")),
            ]
            for i, card in enumerate(homes, 1)
        ]
        lines += [f"**Disclosure:** {disclosure}", "", "**External listings (appears listed):**", ""]
        lines += _table(["Option", "Area", "Room type", "Advertised price", "Found"], table_rows)
        lines += ["", "All options above are external and not verified by Zoiko Rooms."]
        if any(card.get("opportunity_id") for card in homes):
            lines += ["", "To ask Zoiko Rooms to contact a provider, tell me which option."]
        return "\n".join(lines)

    country = str(args.get("country") or "").strip()
    place = f"{city}, {_cell(country)}" if country else city
    nothing = f"No matching Zoiko Rooms listings were found in {place} right now"
    if summary.get("external_search_status") == "NOT_ACTIVATED":
        nothing += ", and searching outside sources isn't available there yet."
    else:
        nothing += ", and I found no rooms from outside sources there either."
    return "\n".join([nothing, "", "You could try a nearby city, or check back soon as new rooms are listed."])
