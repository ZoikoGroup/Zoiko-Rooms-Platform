"""Send the provider agreement for signature once the provider accepted our
terms (ZR-SEARCH-003 SS9 TERMS_ACCEPTED -> AGREEMENT_EXECUTED).

Sending is automatic and fully gated, so it needs no operator approval:
* the case has reached TERMS_ACCEPTED (provider accepted, contact confirmed);
* the market has an approved legal pack with provider outreach enabled;
* the provider has an email address on file and an e-sign provider is configured;
* no agreement exists for the case yet (idempotent).

No fee amount is ever set: ``fee_schedule_ref`` stays empty until a signed
commercial approval exists (ZR-PARTNER-001 "no invented prices").
"""

from __future__ import annotations

import hashlib
import logging

from sqlalchemy.orm import Session

from app.models.external_release import ExternalConversionCase, ProviderAgreement
from app.models.external_search import ExternalOpportunity, ProviderOutreach
from app.services.esign_provider import ESignError, ESignNotConfigured, get_esign_provider
from app.services.external_case_sync import ensure_case, sync_case
from app.services.external_events import emit
from app.services.external_search_crypto import decrypt_contact
from app.services.market_legal_pack import active_pack
from app.services.provider_agreement_text import document_hash, render

logger = logging.getLogger(__name__)


def provider_ref_for(contact: str) -> str:
    """A stable, non-identifying reference for one provider contact."""
    return "prov_" + hashlib.sha256(contact.strip().lower().encode()).hexdigest()[:20]


def maybe_send_agreement(db: Session, case: ExternalConversionCase, opp: ExternalOpportunity) -> ProviderAgreement | None:
    if case.state != "TERMS_ACCEPTED":
        return None
    if db.query(ProviderAgreement).filter_by(case_id=case.id).first() is not None:
        return None  # already drafted/sent: never send twice
    market = case.market_code or opp.market_code
    pack = active_pack(db, market)
    if pack is None or not pack.provider_outreach_enabled:
        return None
    contact = decrypt_contact(opp.provider_contact_encrypted).strip()
    if "@" not in contact:
        return None  # no approved channel to reach the provider
    try:
        provider = get_esign_provider()
    except ESignNotConfigured:
        return None

    # The text is produced from approved inputs only. Schedule A incomplete (or still
    # holding a placeholder) means nothing is sent for this market.
    try:
        text = render(
            zoiko_entity=pack.sender_legal_entity,
            provider_label=opp.provider_name or "the provider named by the signature below",
            market=market or "", terms_version=pack.terms_version,
            schedule=pack.agreement_schedule or {}, lead_protection_days=pack.lead_protection_days,
        )
    except ValueError:
        return None
    agreement = ProviderAgreement(
        case_id=case.id, provider_ref=provider_ref_for(contact), market_code=(market or "")[:2],
        terms_version=pack.terms_version, status="DRAFT", signature_verified=False,
        document_text=text, document_hash=document_hash(text),
    )
    db.add(agreement)
    db.flush()
    try:
        agreement.envelope_ref = provider.send(
            signer_email=contact, reference=f"agreement-{agreement.id}",
            terms_version=agreement.terms_version, market=agreement.market_code,
        )
        agreement.signature_provider = "esign"
    except ESignError:
        logger.exception("e-sign send failed for case %s", case.id)
        db.delete(agreement)  # leave no half-sent record; the next run retries
        db.flush()
        emit(db, "agreement_send_blocked", trace_id="", market=market, actor="system",
             resource_type="case", resource_id=str(case.id), detail="reason=esign_provider_error")
        return None
    emit(db, "agreement_sent", trace_id="", market=market, actor="system",
         resource_type="agreement", resource_id=str(agreement.id), detail=f"terms={agreement.terms_version}")
    return agreement


def process_pending_agreements(db: Session, *, limit: int = 100) -> int:
    """Scheduled job: bring every accepted provider's case up to date and send
    the agreement where the gates allow. Returns how many were sent."""
    from app.services.external_outreach import OUTREACH_FLAG
    from app.services.feature_flags import is_enabled

    if not is_enabled(db, OUTREACH_FLAG):
        return 0
    accepted = (
        db.query(ProviderOutreach)
        .filter(ProviderOutreach.provider_response == "ACCEPTED")
        .order_by(ProviderOutreach.id.desc()).limit(limit).all()
    )
    sent = 0
    for po in accepted:
        opp = db.get(ExternalOpportunity, po.opportunity_id)
        if opp is None:
            continue
        case = sync_case(db, opp, ensure_case(db, opp))
        if maybe_send_agreement(db, case, opp) is not None:
            sent += 1
    db.commit()
    return sent
