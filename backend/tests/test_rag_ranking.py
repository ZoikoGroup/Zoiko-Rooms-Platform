"""Retrieval ranking: rare words and matching titles decide the result, not filler or short chunks."""

from datetime import datetime, timezone

from app.models.kb import KbChunk, KbDocument, KbRelease
from app.services.rag import retrieve


def _doc(db, release, slug, title, text):
    doc = KbDocument(slug=slug, title=title, market="GLOBAL", domain="general", access_class="K0_PUBLIC",
                     status="ACTIVE", release_id=release.id, author="t", owner="t")
    db.add(doc)
    db.flush()
    db.add(KbChunk(document_id=doc.id, section="s", content=text, content_search=text.lower(), chunk_index=0))
    db.flush()


def test_title_match_and_rare_words_win(db_session):
    db = db_session
    rel = KbRelease(version="t-rank", market="GLOBAL", status="ACTIVE", activated_at=datetime.now(timezone.utc))
    db.add(rel)
    db.flush()
    _doc(db, rel, "a", "What is Zoiko Rooms", "Zoiko Rooms is a marketplace for verified private rooms for stays of 30 nights or more.")
    _doc(db, rel, "b", "Review payments", "Zoiko Rooms payments: review the recipient.")
    _doc(db, rel, "c", "Zoiko Rooms pricing for providers", "Landlord plan $29 per month. A one-time listing review charge of $25.")
    top = retrieve(db, "What is Zoiko Rooms?", access_classes=("K0_PUBLIC",), max_results=1)
    assert top and top[0].document.slug == "a"
    fee = retrieve(db, "Is there a listing review fee?", access_classes=("K0_PUBLIC",), max_results=1)
    assert fee and fee[0].document.slug == "c"
    price = retrieve(db, "How much does it cost to list?", access_classes=("K0_PUBLIC",), max_results=1)
    assert price and price[0].document.slug == "c"
