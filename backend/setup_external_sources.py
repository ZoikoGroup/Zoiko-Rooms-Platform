"""Set up external room sources (ZR-SEARCH-003). Run from backend/:

    python setup_external_sources.py status
    python setup_external_sources.py ensure                      # register known sources, approve nothing
    python setup_external_sources.py enable-source rentcast      # approve one source
    python setup_external_sources.py add-site agency.example.co.uk --market GB
    python setup_external_sources.py enable-market GB            # approved legal pack for a market
    python setup_external_sources.py set-schedule GB --file schedule.json   # Legal's Schedule A
    python setup_external_sources.py check rentcast --city Denver   # ONE live request; tells you if the key works
    python setup_external_sources.py enable-flags                # turn discovery + outreach on
    python setup_external_sources.py enable-flags --search-only  # cards only; nothing is emailed to providers

Nothing is on until you run the enable-* commands. Referral fees and billing can
never be enabled here. API keys live in .env; this only reports whether each is set.
"""

import argparse
import json
import sys

from app.db.session import SessionLocal
from app.services import external_setup as setup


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
    ck = sub.add_parser("check", help="make one live request to a source (uses 1 of its requests)")
    ck.add_argument("source_id")
    ck.add_argument("--city", default="Denver")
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
            return 0 if result["ok"] else 1
        if args.cmd == "status":
            print(json.dumps(setup.status(db), indent=2))
            return 0
        if args.cmd == "ensure":
            made = setup.ensure_sources(db)
            print("registered (unapproved):", ", ".join(made) or "nothing new")
        elif args.cmd == "enable-source":
            row = setup.enable_source(db, args.source_id, approved_by=who, display=False if args.no_display else None)
            print(f"{row.source_id}: ACTIVE, display={'on' if row.display_permitted else 'off'}")
        elif args.cmd == "add-site":
            row = setup.add_site(db, args.domain, args.market, approved_by=who)
            print(f"approved site {row.site_domain} for {', '.join(row.territories)}")
        elif args.cmd == "enable-market":
            pack = setup.enable_market(db, args.market, approved_by=who)
            print(f"{pack.market_code}: legal pack v{pack.version} ACTIVE (referral fees stay off)")
        elif args.cmd == "set-schedule":
            with open(args.file, encoding="utf-8") as fh:
                pack = setup.set_schedule(db, args.market, json.load(fh), approved_by=who)
            print(f"{pack.market_code}: Schedule A loaded for pack v{pack.version}; agreements can now be sent")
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
