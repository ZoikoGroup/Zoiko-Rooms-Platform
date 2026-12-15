"""Regression tests: official contact email stays readable, ordinary words no longer read as addresses."""

from app.services.anti_circumvention import sanitizer


def test_own_domain_email_is_kept_other_emails_masked():
    out = sanitizer.sanitize_text("Write to support@zoikorooms.com or bob@gmail.com")
    assert "support@zoikorooms.com" in out
    assert "bob@gmail.com" not in out
    assert "[email masked]" in out
    assert sanitizer.last_masks.get("email") == 1


def test_words_ending_in_st_do_not_start_an_address_match():
    text = "rented for stays of 30 nights or more, just not whole flats; the list is short"
    assert sanitizer.sanitize_text(text) == text


def test_real_street_addresses_are_still_masked():
    out = sanitizer.sanitize_text("I live at 12 Baker Street and 5 High Road")
    assert "Baker" not in out and "High Road" not in out
    assert out.count("[address masked]") == 2
