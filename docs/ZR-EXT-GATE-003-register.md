# ZR-EXT-GATE-003 acceptance register: where each case is tested

Status key: **T** = covered by an automated test, **P** = partly covered (gap named), **H** = needs a human or a real provider (cannot be proven by code).
Test files are in `backend/tests/`. `cert` = `test_external_certification.py` (new for Document 03).

| Case | Condition | Status | Where |
|---|---|---|---|
| C01 | Feed enabled for wrong country | T | cert: market mismatch, registry cross-region |
| C02 | Unknown new capability | T | cert: unknown capability / not approved |
| C03 | API schema changed silently | T | cert: the RentCast adapter reports raw field names; the scheduled sweep degrades the certification on drift |
| C04 | Production licence absent | T | cert: state / no certification; test_source_licence |
| C05 | Display not licensed, fetch allowed | T | cert |
| C06 | Photo rights absent | T | cert: DISPLAY_MEDIA right is deny when absent |
| C07 | Contact use absent | T | cert; test_source_licence (read rights are not contact rights) |
| C08 | Licence expired | T | cert: expiry sweep + licence sweep; test_source_licence |
| C09 | Derivative joining forbidden | T | cert: ENRICH / DERIVE are deny when absent. No code path enriches yet. |
| C10 | Sandbox returns plausible address | T | cert: sandbox / fixture is SANDBOX_ONLY; test_source_events (fixtures rejected) |
| C11 | Production 200 but synthetic sample | T | cert (same) |
| C12 | Credential in client build | T | cert: `scan_client_sources` runs over `src/` in the suite and fails on a provider key, key-shaped literal or public secret variable |
| C13 | listingAgent missing | T | test_external_oc_controls (q06-q08 CONTACT_UNRESOLVED); test_source_events |
| C14 | Owner address, no authority | T | test_external_owner_lookup; test_external_reachability |
| C15 | Whole unit classified as room | T | test_external_candidate_gate; test_external_inventory |
| C16 | Multiple rooms, same property | T | test_external_inventory (canonical key separates rooms) |
| C17 | Duplicate source IDs / photos | P | test_source_events (same listing, two feeds = one candidate). Duplicate photos are not examined. |
| C18 | Geocode mismatch | T | test_external_dq_controls (location quality) |
| C19 | Unit missing flat/bed number | T | test_external_dq_controls (location quality) |
| C20 | Agent identity valid, no mandate | T | test_external_verification_domains (internalize still requires verified authority); test_external_oc_controls |
| C21 | Subletter without written right | T | test_external_verification_domains (sublet permission) |
| C22 | Mandate expired during active room | T | test_external_oc_controls (authority lost) |
| C23 | Source Active, room let | T | test_external_candidate_gate; test_source_events (removal) |
| C24 | Provider assertion past TTL | T | test_external_dq_controls |
| C25 | PMS invalidation, suppress within target | T | test_source_events (removal) + cert: p95 measured and a daily alert is raised when it exceeds 5 minutes |
| C26 | lastSeen updated, no provider check | T | test_external_dq_controls |
| C27 | Out-of-order events | T | test_source_events (older event cannot undo newer data) |
| C28 | Event replay twice | T | test_source_events (replay is idempotent) |
| C29 | Internal match + external candidates | T | test_web_search_zero_match_proof (internal match never opens external) |
| C30 | Internal timeout / partial pages | T | test_web_search_zero_match_proof (indeterminate, external skipped) |
| C31 | Internal complete zero | T | test_web_search_zero_match_proof |
| C32 | External pages fail after partial success | T | cert: a full or failed page is never reported complete (`last_fetch_complete`, shown in feed health) |
| C33 | Contact present, marketing channel barred | T | test_external_oc_controls |
| C34 | Contact suppressed / opted out | T | test_external_oc_controls (q13, q14) |
| C35 | Provider clicked accept, unsigned | T | test_external_oc_controls_2 (q21); test_provider_agreement_sending |
| C36 | Fee-sharing not authorized | T | test_external_dq_controls; cert (NEGOTIATE blocked while the switch is off) |
| C37 | Renter authorizes a different recipient | T | test_external_oc_controls_2 (permission names another provider) |
| C38 | Consent revoked between queue and send | T | test_external_oc_controls (q28, q37) |
| C39 | Unapproved fields in payload | T | test_external_oc_controls_2 (lint, field keys) |
| C40 | Cross-tenant provider access | T | test_external_release_api (wrong provider, other user's case) |
| C41 | Provider returns 429 | T | test_source_health |
| C42 | Provider returns 5xx intermittently | T | test_source_health (breaker) |
| C43 | Fee / cost anomaly | T | cert: `budget_alert` (80%, exhausted, rate anomaly) raises an audit alert; test_source_budget stops calls at the cap |
| C44 | Kill switch mid-journey | T | cert: suspension throws the source kill switch; outreach re-checks at send time |
| C45 | Re-enable after revoked licence without approval | T | cert: only `recertify` + a new signed decision re-enables |

## Built for Document 03

- Certification object, lifecycle, gates G00-G09, rights matrix (10 capabilities), score, decision classes, E01-E11 manifest, nine signatures with separation of duties, suspend / recertify / triggers: `app/services/provider_certification.py`, `app/models/external_certification.py`, migration `0077_provider_certification`.
- Atomic activation rule (SS19.3): `evaluate_enable` / `can_enable`. The website gate enforces it when `EXTERNAL_REQUIRE_CERTIFICATION=true` (default false, so nothing disappears before certifications are recorded).
- Internal API (SS19.1): `/internal/v1/provider-certifications/...` and `/internal/v1/provider-feeds/{id}/health`. Super admin sign-in only (no operator role; the signed-in admin is the actor and signs for themselves); writes need `Idempotency-Key` and leave an immutable receipt. One admin account cannot sign for two functions, so the nine sign-off functions need distinct super admin accounts.
- Provenance (SS5): environment, classification state, schema fingerprint and ingest job on each observation; `PROD_ELIGIBLE` only from a certified production source.
- Suppression latency (SS7.1): received / occurred / publicly suppressed timestamps on source events; p95 report.
- Scheduled job `expire_provider_certifications` (also runs schema-drift, suppression-SLO and cost-anomaly checks via `certification_runtime`).

## Still needs people or a real provider (not code)

Signed source contract and rights matrix (G01), real production credentials and proof (G02), the 14-day / 200-record sample and labelling (G03-G05), DPIA and country privacy review (G06), commercial / fee-sharing decision (G07), pen test and rollback drill (G08), the CTO decision (G09). Until the evidence exists, the records stay UNKNOWN and nothing is enabled.

## Unresolved provider contact (ZR-EXT-OC-002 D02-02, ZR-EXT-DQ-001 RC-01/RC-02)

A room whose source gave no lawful contact is `CONTACT_UNRESOLVED` (a valid end state): nothing is sent, nothing is guessed, and an owner name or mailing address is not treated as a contact.

- Admin entry shows the state, the reason (`NO_SOURCE_CONTACT`, `NO_OWNER_ON_RECORD`, `OWNER_ADDRESS_ONLY`, or `POLICY_BLOCKED`) and the next step: `backend/app/services/contact_resolution.py`.
- Partner-sourcing queue (counts only, most-asked-about first) and four-level contact coverage (any source contact, reachable email, lawfully usable now, unresolved) on the admin Interested rooms page.
- Renter wording: "We're checking this room with the advertiser"; the unreachable message invites widening the search.
- The owner **letter by post** is not a default route: it stays blocked unless both the source registry and the market Legal pack allow `POST`.
- Tests: `backend/tests/test_contact_resolution.py`, `src/components/admin/ExternalInterestsManager.test.tsx`.

## Location-based room verification (ZR-EXT-DQ-001 SS4.1, SS7.1; G03, C18, C19)

A geocode is a claim, not proof a room exists.

- **Evidence, not a flag:** insert-only `external_location_evidence` (migration `0078`). `GEOCODE_EXACT` and `GEOCODE_FUZZY` are kept apart; provider-linked proofs are `LISTING_AUTHORITY_DOCUMENT`, `AUTHENTICATED_VIEWING`, `GEOTAGGED_CAPTURE`, `PROVIDER_ROOM_LINK` (only a hash of the reference is stored).
- **Property corroborated (`CORROBORATED`)** only with an EXACT geocode pass AND at least one provider-linked proof. A geocode alone is `GEOCODED_ONLY` (`LOCATION_UNCONFIRMED`). A failing (`FAILED`) or conflicting (`DISPUTED`) item wins. A verified provider no longer implies a corroborated property.
- **Checks:** not found, house-number or country mismatch, ambiguous result, street-level or postal-centroid only (never a pass), missing unit in a multi-unit building (C19, no quota spent), impossible coordinates, and the source's own coordinates more than `EXTERNAL_LOCATION_OUTLIER_METERS` (default 500) from the geocode (C18). An unreachable geocoder is inconclusive, never a pass.
- **Privacy:** the verified private point is stored encrypted and never returned; the public gets only the approximate location.
- **One building, one place:** candidates with the same canonical building key whose verified points are far apart are reported as a conflict, never silently merged.
- **Super admin API** (sign-in + idempotency key): `/internal/v1/external-candidates/{id}/location[/geocode|/evidence]`, `/location-summary` (counts by state for the G03 sample). A geocode uses map quota, so it runs only when asked.
- Admin trust view (`/api/admin/external-search/opportunities/{id}/trust`) now carries the location state and `exactLocationClaimAllowed` (true only when corroborated).

Still needs people or real data: collecting the provider-linked proofs, and the labelled 98% room-precision sample.
