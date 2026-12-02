"""Turn an opened website card into an opportunity owned by a signed-in renter.

One implementation for both ways a card reaches an account: the renter clicks "interested" while already signed
in (``/claim-card``), or signs up after leaving their details and the saved interest is linked
(``external_interest``). Nothing is contacted and nothing is shared here: this only records the lead for this
renter. Claiming the same card twice returns the same opportunity.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.external_search import ExternalOpportunity
from app.models.user_account import UserAccount
from app.schemas.external_search import ExternalCard
from app.services.external_events import emit
from app.services.external_providers import ExternalCandidate
from app.services.search_orchestrator import persist_external_cards
from app.services.website_card_handle import HandleInvalid


def claim_sealed(
    db: Session,
    user: UserAccount,
    *,
    trace_id: str,
    card: ExternalCard,
    cand: ExternalCandidate | None,
    shared_opp_id: int | None,
    channel: str = "website_claim",
) -> ExternalOpportunity:
    """The renter's opportunity for this card. Raises HandleInvalid when the shared record is gone."""
    opp: ExternalOpportunity | None = None
    private = None
    if shared_opp_id is not None:
        opp = db.get(ExternalOpportunity, shared_opp_id)
        if opp is None:
            raise HandleInvalid("gone")
        private = opp
    elif cand is not None:
        opp = (
            db.query(ExternalOpportunity)
            .filter_by(discovered_by_user_id=user.id, dedupe_hash=cand.dedupe_hash)
            .first()
        )
        private = cand

    if opp is None:
        saved = persist_external_cards(db, [card], user.id, private=[private])
        opp = db.get(ExternalOpportunity, saved[0].opportunity_id)
        if cand is not None:
            # Keep the room's own facts with the lead, so an admin sees them after the search results expire.
            opp.source_listing_id = (cand.external_id or "")[:120] or None
            opp.contact_kind = getattr(cand, "provider_contact_kind", None)  # ZR-EXT-OC-002 SS4: whose contact it is
            opp.raw_data = {
                k: v for k, v in {
                    "bedrooms": cand.bedrooms, "bathrooms": cand.bathrooms, "square_feet": cand.square_feet,
                    "year_built": cand.year_built, "days_on_market": cand.days_on_market,
                    "image_urls": [u for u in (cand.image_urls or ()) if str(u).startswith("https://")][:6],
                    "currency": cand.currency, "country": cand.country,
                    "source_latitude": getattr(cand, "latitude", None), "source_longitude": getattr(cand, "longitude", None),
                }.items() if v not in (None, [], ())
            } or None
    emit(
        db, "external_candidate_found", trace_id=trace_id, market=opp.market_code, actor="renter",
        resource_type="external_opportunity", resource_id=str(opp.id),
        detail=f"source={opp.source_id};channel={channel}",
    )
    return opp
