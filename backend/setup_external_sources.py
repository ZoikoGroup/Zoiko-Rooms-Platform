"""Set up external room sources (ZR-SEARCH-003). Run from backend/:

    python setup_external_sources.py status
    python setup_external_sources.py ensure                      # register known sources, approve nothing
    python setup_external_sources.py enable-source rentcast      # approve one source
    python setup_external_sources.py add-site agency.example.co.uk --market GB
    python setup_external_sources.py enable-market GB            # approved legal pack for a market
    python setup_external_sources.py set-schedule GB --file schedule.json   # Legal's Schedule A
    python setup_external_sources.py check rentcast --city Denver   # ONE live request; tells you if the key works
    python setup_external_sources.py set-licence SRC --licence-id L-1 --effective-from 2026-12-01 \
        [--expires-at 2027-12-01] [--contract-ref REF] [--allow-query yes|no] [--allow-cache yes|no] \
        [--room-records yes|no] [--retention-days N] [--max-age-seconds N] [--webhook-secret-env ENVNAME]
    python setup_external_sources.py golive SRC                  # which evidence is still missing
    python setup_external_sources.py allow-channel SRC POST --market US   # let owners be written to by letter
    python setup_external_sources.py kill SRC [--off]            # stop (or resume) every use of a source
    python setup_external_sources.py reconcile SRC --file feed.json [--apply]   # dry run unless --apply
    python setup_external_sources.py lookup-owner EXTERNAL_ID [--show]   # RENTCAST_OWNER_LOOKUP_ENABLED=true; 1 request
    python setup_external_sources.py verify-chain [--last N]     # tamper check on the audit chain
    python setup_external_sources.py enable-flags                # turn discovery + outreach on
    python setup_external_sources.py enable-flags --search-only  # cards only; nothing is emailed to providers
    python setup_external_sources.py deploy-sync                 # run by every deploy; see external_setup.deploy_sync

Nothing is on until you run the enable-* commands. Referral fees and billing can
never be enabled here. API keys live in .env; this only reports whether each is set.
"""

import argparse
import json
import sys
from datetime import datetime, timezone

from app.db.session import SessionLocal
from app.services import external_setup as setup


def _when(value: str | None):
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("ensure")
    es = sub.add_parser("enable-source")
    es.add_argument("source_id")
    es.add_argument("--no-display", action="store_true", help="approve for internal use only (no cards shown)")
    site = sub.add_parser("add-site")
    site.add_argument("domain")
    site.add_argument("--market", action="append", required=True)
    em = sub.add_parser("enable-market")
    em.add_argument("market")
    ss = sub.add_parser("set-schedule", help="load Legal's Schedule A for a market (see docs/legal)")
    ss.add_argument("market")
    ss.add_argument("--file", required=True)
    op = sub.add_parser("set-outreach-policy", help="record Legal's provider-contact decision for a market (lawful basis, notice, sender address)")
    op.add_argument("market")
    op.add_argument("--lawful-basis", required=True)
    op.add_argument("--privacy-url", required=True)
    op.add_argument("--postal-address", default="")
    op.add_argument("--allow-individuals", action="store_true", help="also contact sole traders / unknown subscribers (default: no)")
    ck = sub.add_parser("check", help="make one live request to a source (uses 1 of its requests)")
    ck.add_argument("source_id")
    ck.add_argument("--city", default="Denver")
    sl = sub.add_parser("set-licence", help="record the licence evidence Legal holds for a source")
    sl.add_argument("source_id")
    sl.add_argument("--licence-id")
    sl.add_argument("--effective-from")
    sl.add_argument("--expires-at")
    sl.add_argument("--contract-ref")
    for flag in ("allow-query", "allow-cache", "allow-resyndication", "allow-ai-processing", "room-records"):
        sl.add_argument("--" + flag, choices=("yes", "no"))
    sl.add_argument("--retention-days", type=int)
    sl.add_argument("--max-age-seconds", type=int)
    sl.add_argument("--geography", action="append")
    sl.add_argument("--backlink")
    sl.add_argument("--webhook-secret-env")
    ac = sub.add_parser("allow-channel", help="permit a contact channel (e.g. POST = a printed letter) for a source and a market")
    ac.add_argument("source_id")
    ac.add_argument("channel")
    ac.add_argument("--market", required=True)
    gl = sub.add_parser("golive", help="list the evidence still missing before a source can go live")
    gl.add_argument("source_id")
    ks = sub.add_parser("kill", help="kill switch: stop all use of a source immediately")
    ks.add_argument("source_id")
    ks.add_argument("--off", action="store_true", help="resume the source")
    rc = sub.add_parser("reconcile", help="compare a partner feed file with what we hold (dry run by default)")
    rc.add_argument("source_id")
    rc.add_argument("--file", required=True)
    rc.add_argument("--apply", action="store_true")
    lo = sub.add_parser("lookup-owner", help="look up the owner of one cached RentCast room (uses 1 request unless stored)")
    lo.add_argument("external_id", help="the room's external id, e.g. from the listing cache")
    lo.add_argument("--address", help="override the address held in the listing cache")
    lo.add_argument("--show", action="store_true", help="print the owner details in full (default: masked)")
    vc = sub.add_parser("verify-chain", help="check the audit hash chain holding external-search evidence")
    vc.add_argument("--last", type=int, default=None, help="only the most recent N chained rows")
    sub.add_parser("deploy-sync", help="run by every deploy: enable RentCast search cards from the RENTCAST_LICENCE_* "
                                       "env evidence; never calls RentCast and never turns on outreach")
    ef = sub.add_parser("enable-flags")
    ef.add_argument("--search-only", action="store_true",
                    help="search and cards only; provider outreach stays off, so nothing is emailed to a provider")
    args = p.parse_args(argv)

    who = setup.operator_label()
    db = SessionLocal()
    try:
        if args.cmd == "check":
            result = setup.check_source(args.source_id, args.city)
            print(json.dumps(result, indent=2))
            if result["ok"] and result.get("listings_returned"):
                # A real, non-fixture response is the LIVE_API_ACCESS evidence.
                setup.mark_live_verified(db, args.source_id, approved_by=who)
                db.commit()
            return 0 if result["ok"] else 1
        if args.cmd == "status":
            print(json.dumps(setup.status(db), indent=2))
            return 0
        if args.cmd == "ensure":
            made = setup.ensure_sources(db) + setup.ensure_catalog_sources(db)
            print("registered (unapproved):", ", ".join(made) or "nothing new")
        elif args.cmd == "enable-source":
            row = setup.enable_source(db, args.source_id, approved_by=who, display=False if args.no_display else None)
            print(f"{row.source_id}: ACTIVE, display={'on' if row.display_permitted else 'off'}")
        elif args.cmd == "lookup-owner":
            from app.services import external_owner_lookup as owners
            address = args.address or owners.cached_listing_address(db, args.external_id)
            result = owners.lookup_owner(db, external_id=args.external_id, address=address)
            mask = (lambda s: s) if args.show else (lambda s: (s[:1] + "***") if s else s)
            out = {"status": result.status, "request_made": result.request_made, "reasons": list(result.reasons)}
            if result.owner:
                out["owner"] = {
                    "names": [mask(n) for n in result.owner.names], "type": result.owner.owner_type,
                    "mailing_address": mask(result.owner.mailing_address),
                    "owner_occupied": result.owner.owner_occupied,
                }
            print(json.dumps(out, indent=2))
            return 0 if result.status in (owners.FOUND, owners.NOT_FOUND, owners.CACHED_FOUND, owners.CACHED_NOT_FOUND) else 1
        elif args.cmd == "verify-chain":
            from app.services.evidence_chain import verify_chain
            report = verify_chain(db, limit=args.last)
            print(f"chain OK: {report.checked} rows verified" if report.ok
                  else f"CHAIN BROKEN at audit row {report.first_bad_id}: {report.reason}")
            return 0 if report.ok else 1
        elif args.cmd == "set-licence":
            yn = lambda v: None if v is None else v == "yes"  # noqa: E731
            row = setup.set_licence(
                db, args.source_id, approved_by=who, licence_id=args.licence_id,
                effective_from=_when(args.effective_from), expires_at=_when(args.expires_at),
                contract_ref=args.contract_ref, allow_query=yn(args.allow_query), allow_cache=yn(args.allow_cache),
                allow_resyndication=yn(args.allow_resyndication), allow_ai_processing=yn(args.allow_ai_processing),
                includes_room_unit_records=yn(args.room_records), retention_days=args.retention_days,
                max_acceptable_age_seconds=args.max_age_seconds, geography_limit=args.geography,
                backlink_requirement=args.backlink, webhook_secret_env=args.webhook_secret_env,
            )
            print(f"{row.source_id}: licence evidence recorded")
        elif args.cmd == "allow-channel":
            row, pack = setup.allow_channel(db, args.source_id, args.channel, market=args.market, approved_by=who)
            print(f"{row.source_id}: channels {row.outreach_channels}; {pack.market_code} legal pack: {pack.permitted_outreach_channels}")
        elif args.cmd == "golive":
            from app.services.source_licence import golive_gaps
            row = db.query(setup.SourceRightRegistry).filter_by(source_id=args.source_id).first()
            if row is None:
                raise ValueError(f"unknown source {args.source_id!r}")
            gaps = golive_gaps(row)
            print("ready for production" if not gaps else "missing: " + ", ".join(gaps))
            return 0 if not gaps else 1
        elif args.cmd == "kill":
            row = setup.set_kill_switch(db, args.source_id, on=not args.off, approved_by=who)
            print(f"{row.source_id}: kill switch {'ON (all use stopped)' if row.kill_switch else 'off'}")
        elif args.cmd == "reconcile":
            from app.services.source_reconcile import ReconcileRefused, reconcile
            with open(args.file, encoding="utf-8") as fh:
                items = json.load(fh)
            try:
                print(json.dumps(reconcile(db, source_id=args.source_id, items=items, dry_run=not args.apply), indent=2))
            except ReconcileRefused as exc:
                print("refused:", ", ".join(exc.reasons), file=sys.stderr)
                db.rollback()
                return 2
        elif args.cmd == "add-site":
            row = setup.add_site(db, args.domain, args.market, approved_by=who)
            print(f"approved site {row.site_domain} for {', '.join(row.territories)}")
        elif args.cmd == "enable-market":
            pack = setup.enable_market(db, args.market, approved_by=who)
            print(f"{pack.market_code}: legal pack v{pack.version} ACTIVE (referral fees stay off)")
        elif args.cmd == "set-outreach-policy":
            pack = setup.set_outreach_policy(
                db, args.market, lawful_basis_note=args.lawful_basis, privacy_notice_url=args.privacy_url,
                sender_postal_address=args.postal_address, allow_individual_outreach=args.allow_individuals, approved_by=who,
            )
            print(f"{pack.market_code}: outreach policy recorded (individuals "
                  f"{'allowed' if pack.allow_individual_outreach else 'excluded'})")
        elif args.cmd == "set-schedule":
            with open(args.file, encoding="utf-8") as fh:
                pack = setup.set_schedule(db, args.market, json.load(fh), approved_by=who)
            print(f"{pack.market_code}: Schedule A loaded for pack v{pack.version}; agreements can now be sent")
        elif args.cmd == "deploy-sync":
            for line in setup.deploy_sync(db, approved_by=who):
                print("deploy-sync:", line)
        elif args.cmd == "enable-flags":
            print("enabled:", ", ".join(setup.enable_flags(db, approved_by=who, search_only=args.search_only)))
        db.commit()
        return 0
    except (ValueError, OSError) as exc:  # includes bad JSON (a ValueError)
        db.rollback()
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
