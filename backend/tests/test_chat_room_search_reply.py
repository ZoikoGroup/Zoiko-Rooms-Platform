"""Room search replies are written from the data, matching the marketing website."""
import json

from app.services import chat_service
from app.services.anti_circumvention import sanitizer
from app.services.room_search_reply import NEEDS_CITY, UNAVAILABLE, room_search_reply, search_arguments, search_words

ARGS = {"city": "London", "country": "United Kingdom"}


def _summary(**extra):
    return {"disclosure_text": "Disclosure.", "external_search_status": "COMPLETE", **extra}


def test_internal_listings_are_a_table():
    room = {"type": "internal", "name": "Oak | Room", "city": "London", "roomType": "private_room",
            "pricePerMonth": 12000, "currency": "INR", "verificationStatus": "INTERNAL_UNVERIFIED"}
    reply = room_search_reply(ARGS, [_summary(), room], "london")
    assert "| 1 | **Oak   Room** | London | private room | ₹12,000 per month | Verification incomplete |" in reply
    assert sanitizer.sanitize_text(reply) == reply


def test_external_rooms_say_which_country_they_are_in():
    card = {"type": "external_masked", "location_city": "London", "location_region": "OH", "rent_monthly": 1250,
            "currency": "USD", "last_seen_at": "2026-12-28T10:00:00Z", "opportunity_id": 7}
    office = {"type": "external_masked", "room_type": "office"}
    reply = room_search_reply(ARGS, [_summary(), {"searched_country": "United States"}, card, office], "london")
    assert "I found nothing in London, United Kingdom. These rooms are in **London, United States**." in reply
    assert "| 1 | London, OH | Room | advertised price, about USD 1,250 per month | 28 Dec 2026 |" in reply
    assert "| 2 |" not in reply
    assert "contact a provider" in reply
    assert sanitizer.sanitize_text(reply) == reply


def test_nothing_found():
    reply = room_search_reply(ARGS, [_summary(external_search_status="NOT_ACTIVATED")], "london")
    assert reply.startswith("No matching Zoiko Rooms listings were found in London, United Kingdom right now")
    assert "isn't available there yet" in reply


def test_fixed_answers():
    assert room_search_reply({}, [{"info": "No city given."}], "find me a room") == NEEDS_CITY
    assert room_search_reply(ARGS, [{"error": "Tool failed: couldn't fetch that data."}], "london") == UNAVAILABLE
    assert "rooms to live in only" in room_search_reply(ARGS, [_summary()], "a studio in London")


def test_left_to_the_model():
    assert room_search_reply(ARGS, [_summary()], "contact the provider of option 2") is None
    assert room_search_reply(ARGS, [{"info": "The search_rooms tool family is currently disabled."}], "london") is None


def test_a_country_counts_as_named_only_if_the_user_typed_it():
    raw = '{"city":"London","country":"United Kingdom","country_named_by_user":true,"limit_external":3}'
    args = json.loads(search_arguments(raw, "london."))
    assert args["country_named_by_user"] is False
    assert "limit_external" not in args
    assert json.loads(search_arguments(raw, "London, UK"))["country_named_by_user"] is True
    assert json.loads(search_arguments(raw, "show us London"))["country_named_by_user"] is False


def test_a_country_given_before_the_city_still_counts():
    def said(*turns):
        return [{"role": role, "content": content} for role, content in turns]

    answered = said(("user", "uk"), ("assistant", "Which city or town in the United Kingdom are you interested in?"),
                    ("user", "london"))
    assert search_words(answered) == "uk\nlondon"
    reworded = said(("user", "uk"), ("assistant", "Could you tell me which city or town in the UK you\u2019re looking in?"),
                    ("user", "london"))
    assert search_words(reworded) == "uk\nlondon"
    # A finished search ends the request: its country is not carried into the next one.
    later = answered + said(("assistant", "Here's what the search returned."), ("user", "rooms in Hyderabad"))
    assert search_words(later) == "rooms in Hyderabad"


def test_brand_misspellings_are_corrected():
    assert chat_service._fix_brand("Zozo Rooms, zoko rooms and Zoiko Rooms") == "Zoiko Rooms, Zoiko rooms and Zoiko Rooms"
