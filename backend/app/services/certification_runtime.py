"""Runtime observations that feed certification (ZR-EXT-GATE-003 SS5.3, SS7.1, SS10, SS16).

* ``note_fetch`` -- an adapter reports the raw field names it received and whether the page was full.
  The names become a schema fingerprint compared with the certified one (C03); a full page means more
  rows may exist, so a "complete results" claim is refused (C32).
* ``budget_alert`` -- a source spending faster than the month allows, or near its cap (C43).
* ``run_checks`` -- the scheduled sweep: drift, suppression SLO and cost anomaly. It alerts through the
  audit chain and, for drift, degrades the certification so the feature stops until it is reviewed.

Everything is in-process and best effort: a failure here must never break a search.
"""

from __future__ import annotations

import calendar
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy.orm import Session

from app.models.external_certification import ProviderCertification
from app.services import source_budget
from app.services.audit_ext import log_external_search_event
from app.services.certification_metrics import SUPPRESSION_P95_TARGET_SECONDS, suppression_report
from app.services.external_provenance import check_schema_drift, schema_fingerprint

logger = logging.getLogger(__name__)
_LOCK = threading.Lock()
_observed: dict[str, dict[str, Any]] = {}
_alerted: set[str] = set()


def note_fetch(source_id: str, field_names: Iterable[str], *, rows: int, limit: int, ok: bool = True) -> None:
    """Record what a source just returned. ``limit`` is the page size asked for; a full page is incomplete."""
    try:
        names = {str(n) for n in field_names}
        with _LOCK:
            entry = _observed.setdefault(source_id, {"fields": set(), "complete": None, "at": None})
            entry["fields"] |= names
            entry["complete"] = bool(ok) and not (limit > 0 and rows >= limit)
            entry["at"] = datetime.now(timezone.utc)
    except Exception:  # noqa: BLE001
        logger.warning("noting a fetch for %s failed", source_id, exc_info=True)


def observed_fingerprint(source_id: str) -> str | None:
    with _LOCK:
        entry = _observed.get(source_id)
        return schema_fingerprint(entry["fields"]) if entry and entry["fields"] else None


def last_fetch_complete(source_id: str) -> bool | None:
    """True only when the last fetch succeeded and returned less than a full page. None = never fetched."""
    with _LOCK:
        entry = _observed.get(source_id)
        return None if entry is None else entry["complete"]


def reset() -> None:
    with _LOCK:
        _observed.clear()
        _alerted.clear()


def budget_alert(source_id: str, cap: int, now: datetime | None = None) -> str | None:
    """Why spend on ``source_id`` looks wrong this month, or None. Needs a cap; with none there is no budget."""
    if cap <= 0:
        return None
    now = now or datetime.now(timezone.utc)
    used = source_budget.used(source_id, now)
    if used >= cap:
        return "BUDGET_EXHAUSTED"
    if used >= 0.8 * cap:
        return "BUDGET_80_PERCENT"
    days = calendar.monthrange(now.year, now.month)[1]
    expected = cap * (now.day / days)
    if used >= 5 and used > 2 * expected:
        return "BUDGET_RATE_ANOMALY"  # on course to use far more than the month allows
    return None


def _alert_once(db: Session, key: str, action: str, resource_id: str, reason: str) -> bool:
    with _LOCK:
        if key in _alerted:
            return False
        _alerted.add(key)
    log_external_search_event(db, action=action, resource_type="provider_certification", resource_id=resource_id,
                              reason=reason[:480])
    return True


def run_checks(db: Session, now: datetime | None = None) -> dict[str, int]:
    """Scheduled sweep. Returns counts of drifts, SLO breaches and cost alerts raised."""
    from app.services.external_providers import monthly_cap

    now = now or datetime.now(timezone.utc)
    drifts = slo = cost = 0
    providers = {(c.provider_id, c.market_code) for c in db.query(ProviderCertification).all()}
    for provider_id, market in sorted(providers):
        fp = observed_fingerprint(provider_id)
        if fp and check_schema_drift(db, provider_id, market, fp):
            drifts += 1
        report = suppression_report(db, provider_id)
        if report["within_target"] is False and _alert_once(
            db, f"slo:{provider_id}:{now:%Y-%m-%d}", "certification.suppression_slo_breach", provider_id,
            f"p95={report['p95_seconds']:.0f}s target={SUPPRESSION_P95_TARGET_SECONDS}s",
        ):
            slo += 1
        code = budget_alert(provider_id, monthly_cap(provider_id), now)
        if code and _alert_once(db, f"cost:{provider_id}:{now:%Y-%m}:{code}", "certification.cost_anomaly", provider_id, code):
            cost += 1
    return {"drifts": drifts, "slo_breaches": slo, "cost_alerts": cost}
