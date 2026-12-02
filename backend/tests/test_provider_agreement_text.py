"""The provider agreement text (ZR-PARTNER-001 sections 5-6)."""

import pytest

from app.services import provider_agreement_text as T

FULL = {k: f"Value for {k}" for k in T.SCHEDULE_REQUIRED}


def _render(**over):
    args = dict(zoiko_entity="Zoiko Realty Group Inc.", provider_label="Acme Lettings", market="GB",
                terms_version="1", schedule=FULL, lead_protection_days=90)
    return T.render(**{**args, **over})


def test_has_all_twenty_clauses_in_order_with_schedule_a():
    text = _render()
    assert [n for n, _, _ in T.CLAUSES] == list(range(1, 21))
    for n, title, _ in T.CLAUSES:
        assert f"\n{n}. {title}\n" in "\n" + text
    assert "SCHEDULE A — MARKET DEAL SHEET" in text


def test_no_template_placeholder_is_left_in_the_text():
    text = _render()
    assert "[" not in text and "{" not in text and "}" not in text


def test_parties_and_incident_period_are_filled_from_approved_inputs():
    text = _render(zoiko_entity="Zoiko Test Ltd", provider_label="Bright Rooms LLP")
    assert "by Zoiko Test Ltd (“Zoiko”) and Bright Rooms LLP (“Provider”)" in text
    assert f"within {FULL['incident_notice_period']}" in text


def test_states_no_fee_and_no_rent_handling():
    text = _render()
    assert "No fee is payable by Provider under this Agreement." in text
    assert "No fee is presumed from a conversation, view, lead discovery" in text
    assert "Zoiko shall not receive, hold, settle, split or disburse rent, deposits or holding payments." in text
    assert "Fee rate or amount and currency: Not applicable" in text
    assert "%" not in text  # no percentage or amount is ever written in


def test_text_is_deterministic_and_hash_changes_with_any_edit():
    assert _render() == _render() and T.document_hash(_render()) == T.document_hash(_render())
    assert T.document_hash(_render()) != T.document_hash(_render(provider_label="Someone Else"))


def test_protected_period_only_when_the_market_sets_one():
    assert "90 days from introduction" in _render()
    assert "Protected referral period: none" in _render(lead_protection_days=None)


@pytest.mark.parametrize("bad", [None, "", "   ", "[Governing law]", "[ to be completed ]"])
def test_incomplete_or_placeholder_schedule_cannot_be_rendered(bad):
    with pytest.raises(ValueError, match="governing_law"):
        _render(schedule={**FULL, "governing_law": bad})


def test_missing_fields_are_named():
    assert T.missing_schedule_fields({}) == list(T.SCHEDULE_REQUIRED)
    assert T.missing_schedule_fields(FULL) == []
    assert T.missing_schedule_fields(None) == list(T.SCHEDULE_REQUIRED)
