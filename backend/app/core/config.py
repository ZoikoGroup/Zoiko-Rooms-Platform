from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Anchor .env to the backend package root so settings load regardless of the
# working directory uvicorn (or an IDE run config) is started from.
BACKEND_DIR = Path(__file__).resolve().parents[2]

# Placeholder secrets that must never be used beyond local development. If
# ENVIRONMENT=production is set alongside any of these, the app refuses to boot.
PLACEHOLDER_JWT_SECRETS = ("dev-secret-change-me", "change-me", "changeme", "secret")
# The live site. Production email buttons fall back to it if no public https address is configured.
PRODUCTION_SITE_URL = "https://app.zoikorooms.com"

PLACEHOLDER_PASSWORDS = ("change-this-password", "change-me", "changeme", "password", "password123")
# A real, valid Fernet key (unlike JWT_SECRET/SEED_ADMIN_PASSWORD's plain
# placeholder strings, Fernet requires exactly 32 url-safe base64 bytes --
# an arbitrary human-readable placeholder string would just crash
# encrypt_json/decrypt_json in every dev/test run). Publicly known and
# committed to source control by design -- it must never be the key any
# real deployment actually uses, same as every other "change-this" default.
DEV_FIELD_ENCRYPTION_KEY = "r9v5IfBTi6JMliPvOaRnR34vW4O8OP5Gq6X9NDpMAgQ="
PLACEHOLDER_FIELD_ENCRYPTION_KEYS = (DEV_FIELD_ENCRYPTION_KEY,)


# ZR-PAY-CFG-001 Section 9 capabilities Zoiko Rooms must never have on.
RENTAL_MONEY_MOVEMENT_FLAGS = (
    "rent_collection_enabled",
    "deposit_collection_enabled",
    "host_payouts_enabled",
    "escrow_enabled",
    "wallet_enabled",
    "split_settlement_enabled",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    # Fail closed: a deployment that forgets to set ENVIRONMENT gets every
    # production safety check below (real Stripe key, real encryption key,
    # secure cookies...) instead of silently running in development mode --
    # where payments complete as simulated "paid" with no money moving.
    # Local dev and tests must say ENVIRONMENT=development explicitly.
    environment: str = "production"
    database_url: str = "postgresql+psycopg://zoiko:zoiko@localhost:5432/zoiko_rooms"
    jwt_secret: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440
    # "Remember me" on the customer sign-in page (and the Android app): how long that
    # session lasts. Still ended early by a password change or "sign out other sessions".
    user_remember_days: int = 30
    # ZR-PAY-LINK-003 Section 8.1: "Sensitive financial fields are encrypted
    # and masked" -- the key for app/core/field_encryption.py's Fernet
    # helper (RentalPaymentInstruction.encrypted_bank_details, the first
    # at-rest-encrypted field in this codebase). A dev-only placeholder here
    # is fine (see _validate_production below); generate a real one with
    # `python -c "from cryptography.fernet import Fernet;
    # print(Fernet.generate_key().decode())"` for any real deployment.
    field_encryption_key: str = DEV_FIELD_ENCRYPTION_KEY
    # Identity verification is a face match run on this server (services/identity/face_match.py): the selfie is
    # compared with the face on the uploaded identity document. Same-person scores are cosine similarities
    # (OpenCV SFace): at or above `face_match_pass` the identity is verified; below `face_match_fail` the faces are
    # clearly different (declined); in between the person is asked to retake the photos. Calibrate on your own
    # photos: a genuine selfie against a small printed ID photo commonly scores 0.4-0.6.
    face_match_pass: float = 0.40
    face_match_fail: float = 0.25
    # ONNX models (run `python download_face_models.py`); relative paths are from the backend folder.
    face_detector_model: str = "models/yunet.onnx"
    face_recognizer_model: str = "models/sface.onnx"
    # Provider written into new country packs; packs are edited afterwards.
    identity_default_provider: str = "face_match"
    # Comma-separated allow-list. Includes the authenticated platform frontend
    # and the public marketing site (local dev + deployed) so the anonymous
    # assistant widget can call /api/public/assistant cross-origin.
    cors_origins: str = (
        "http://localhost:3000,http://localhost:3001,"
        "https://zoikorooms.com,https://www.zoikorooms.com,https://app.zoikorooms.com"
    )
    cookie_secure: bool = False
    # None scopes the cookie to the exact request host (required for localhost, and
    # for cross-domain setups like Vercel + Render). Set to ".zoikorooms.com" in
    # production once frontend/backend share that domain.
    cookie_domain: str | None = None
    seed_admin_email: str = "admin@zoikorooms.com"
    seed_admin_password: str = "change-this-password"

    public_api_url: str = "http://localhost:8000"
    upload_dir: str = "uploads"
    max_upload_size_mb: int = 8

    # USER identity documents are never served through the public /uploads static
    # route -- they live in their own directory that main.py never mounts.
    identity_upload_dir: str = "secure_uploads/identity"
    identity_document_max_size_mb: int = 10

    # Host-submitted property/lister evidence (models/property_verification.py)
    # -- same never-publicly-mounted convention as identity_upload_dir.
    property_verification_upload_dir: str = "secure_uploads/property_verification"
    property_verification_document_max_size_mb: int = 10

    # ZR-PROPERTY-VERIFY-001 Sections 3-4 location adapter (services/location.py).
    # Google Maps Platform is primary; Mapbox and HERE are pre-qualified
    # secondaries tried in order on outage / quota / coverage gap. All three
    # are SERVER credentials -- restrict them by IP and to the APIs used
    # (Google: Places API (New), Address Validation API, Geocoding API) and
    # never send them to the browser; the browser map uses its own
    # referrer-restricted web key (NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_KEY).
    # With no credentials the host completes the manual structured-address
    # path and evidence / review decides.
    google_maps_api_key: str = ""
    mapbox_access_token: str = ""
    here_api_key: str = ""
    location_provider: str = "google"
    location_fallback_providers: str = "mapbox,here"
    location_fallback_enabled: bool = True
    geocoding_timeout_seconds: float = 6.0
    property_location_upload_dir: str = "secure_uploads/property_location"
    # ZR-AUTHORITY-002 authority evidence (encrypted at rest, never publicly mounted).
    authority_upload_dir: str = "secure_uploads/authority"
    # Property / authority verification: a name, address line or postal code on
    # a document counts as matching the entered details at this confidence or
    # above (services/match_confidence.py) -- tolerant of small OCR / typing
    # differences, never of a different person or house number.
    document_match_threshold: float = 0.75
    # Optional ClamAV daemon (clamd, TCP INSTREAM) for evidence uploads
    # (core/upload_scan.py). Unset = structural checks only, scan_status
    # NOT_SCANNED; a configured scanner that can't answer marks ERROR and the
    # evidence goes to a reviewer.
    clamav_host: str = ""
    clamav_port: int = 3310
    clamav_timeout_seconds: float = 10.0

    # ZR-ENG-CLR-004 Section 13.1/AC-08: executed agreement PDFs, stored once
    # per AgreementVersion and never regenerated/overwritten -- same
    # never-publicly-mounted directory convention as identity_upload_dir.
    agreement_document_dir: str = "secure_uploads/agreements"
    # ZR-ENG-CLR-005 Section 13.1: one immutable PDF per successful
    # SimulatedPayment, same never-publicly-mounted convention.
    receipt_document_dir: str = "secure_uploads/receipts"
    # ZR-ENG-CLR-005 Section 6.3/13.1: one immutable PDF per PAID PayoutRecord.
    payout_statement_document_dir: str = "secure_uploads/payout_statements"
    # ZR-ENG-CLR-005 Section 13.1/AC-26: one immutable PDF per PAID PayoutRecord's fee line.
    service_fee_invoice_document_dir: str = "secure_uploads/service_fee_invoices"
    # ZR-ENG-CLR-005 Section 13.1: one immutable, host-issued PDF per RENT
    # Obligation (the request for payment; PaymentReceipt above is its
    # after-the-fact counterpart -- proof payment was actually made).
    rent_invoice_document_dir: str = "secure_uploads/rent_invoices"
    # ZR-ENG-CLR-010 Section 21: dispute evidence originals -- never publicly
    # mounted, same convention as identity_upload_dir. Disclosure class (not
    # the storage location) is what gates who can ever fetch one back out.
    evidence_upload_dir: str = "secure_uploads/dispute_evidence"
    # Help & Support attachments (models/support_ticket.py) -- never mounted.
    support_upload_dir: str = "secure_uploads/support"
    avatar_upload_dir: str = "secure_uploads/avatars"
    email_change_token_expire_minutes: int = 60
    # The confirm-your-email link sent at signup (crud/user_settings.py).
    email_confirm_token_expire_minutes: int = 1440
    # Dashboard revenue is reported in one currency (services/fx.py). Rates are
    # "1 unit of <currency> = N US dollars", set by hand -- never fetched --
    # so totals are stable and auditable. Override in .env as JSON, e.g.
    # FX_RATES_TO_USD={"GBP": 1.27, "INR": 0.012}, and record the date the
    # rates were taken in FX_RATES_AS_OF. The defaults are approximate and
    # cover every currency a listing can use (models/listing.py
    # SUPPORTED_CURRENCIES -- tests/test_fx.py keeps the two in step).
    fx_rates_to_usd: dict[str, float] = {
        "USD": 1.0, "GBP": 1.27, "EUR": 1.08, "INR": 0.012, "AUD": 0.66, "CAD": 0.73, "AED": 0.27, "SGD": 0.74,
        "NZD": 0.60,
    }
    fx_rates_as_of: str = ""
    evidence_document_max_size_mb: int = 10
    # ZR-ENG-CLR-010 Section 20: "Maker-checker: Mandatory above configured
    # thresholds or for safety/legal/manual override cases." A reasonable
    # MVP default, not a verified regulatory figure -- same REVIEW_REQUIRED
    # honesty every MarketPolicyPack field already carries. Flat
    # platform-wide value (Section 20 doesn't ask for this to vary by
    # jurisdiction the way deposit/termination policy does).
    dispute_financial_hold_maker_checker_threshold: float = 10000.0
    # ZR-ENG-CLR-005 Section 9.1: how long a dispatched payment attempt may sit
    # PENDING at the (simulated) provider before reconcile_stalled_payments is
    # allowed to fail it -- same on-demand-sweep shape as
    # signature_provider_dispatch's deadline handling.
    payment_provider_dispatch_timeout_minutes: int = 30

    # Real Stripe integration -- collection (Payment Intents) and payout
    # (Connect: Connected Accounts + Transfers). Left blank, every Stripe
    # call site in app/services/stripe_client.py falls back to exactly the
    # pre-existing simulated behavior (a generated id, no network call) --
    # same "test mode with no real adapter" posture SimulatedPayment already
    # had, just extended so setting real keys activates the real path
    # without any other code change.
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    # Both point at RecipientRentalPaymentsManager (the only page that
    # renders ProviderAccountManager / "Connect payment account" /
    # "Resume onboarding") -- there is no dedicated /host/payouts page.
    # Production: https://app.zoikorooms.com/account/host/payments (render.yaml).
    stripe_connect_refresh_url: str = "http://localhost:3000/account/host/payments"
    stripe_connect_return_url: str = "http://localhost:3000/account/host/payments"
    # ZR-PAY-002 Section 6/13: the Listing Fee is a separate Zoiko-own-account
    # checkout from the rent/payout domain above (see models/listing_fee.py's
    # own module docstring for why). Ops may register it as its own Stripe
    # webhook endpoint with its own signing secret; blank falls back to
    # stripe_webhook_secret so a single-endpoint Stripe setup keeps working
    # unchanged.
    stripe_listing_fee_webhook_secret: str = ""
    # ZR-PAY-002 Section 13.1: one immutable PDF per SUCCEEDED ListingFeePayment.
    # Same never-publicly-mounted secure_uploads/ convention as
    # receipt_document_dir above, own directory/module (core/listing_fee_
    # receipt_documents.py) since it's its own document series in its own domain.
    listing_fee_receipt_document_dir: str = "secure_uploads/listing_fee_receipts"
    # ZR-PAY-002 Section 10/13 'Retention: Minimum/maximum retention...
    # Follow jurisdiction policy.' A reasonable default for financial
    # evidence (7 years), not a verified legal figure for any specific
    # jurisdiction -- same REVIEW_REQUIRED honesty as every other numeric
    # default in this codebase (e.g. MarketPolicyPack.identity_evidence_
    # retention_days). Flat platform-wide value rather than a MarketPolicyPack
    # column: this domain (models/rental_payment.py) is deliberately kept
    # independent of that table's schema (Section 12.1's architecture rule).
    rental_payment_evidence_retention_days: int = 2555

    # ZR-ENG-CLR-010 Section 20/24, QA-Q19: the same "mandatory above
    # configured thresholds or for safety/legal/manual override cases" rule
    # Section 20 states for financial holds, applied to who may record an
    # external proceeding's decision -- below every trigger, the admin who
    # filed the proceeding may also record its outcome; at/above one, a
    # second, different admin must (crud/dispute_external_proceeding.py's
    # _requires_external_proceeding_dual_control). A reasonable MVP default,
    # not a verified regulatory figure, same as the financial-hold threshold above.
    dispute_external_proceeding_dual_control_threshold: float = 10000.0
    # ZR-ENG-CLR-010 Section 20/AC-10: "time/review bounded" -- a reasonable
    # MVP default review window for a financial hold that opens with no
    # case-officer-supplied review_at, not a verified legal/regulatory
    # figure (same honesty as every other fixed-window constant in this
    # codebase, e.g. the 7-day internal review window).
    dispute_financial_hold_default_review_days: int = 30

    frontend_url: str = "http://localhost:3000"
    # Site address put in links inside emails (password reset, confirmations, "open the website"
    # buttons). Empty = the live site (app.zoikorooms.com). Kept apart from frontend_url because that one is also where
    # Stripe sends people back to, which has to stay on the machine running the app.
    public_site_url: str = ""
    # Indicative exchange-rate overrides for the Find a Room price filter (see app/core/fx.py):
    # a JSON object of US dollars per unit, e.g. {"GBP": 1.31, "INR": 0.0118}. Empty = built-in defaults.
    fx_rates_json: str = ""
    # When those rates were last checked, shown to visitors (free text, e.g. "2026-10-29").
    fx_rates_as_of: str = ""
    # Find a Room price filter: where to look up a visitor's country from their IP when the host/CDN sends no
    # country header (see app/core/visitor_currency.py). "{ip}" is replaced; the response must be the plain
    # 2-letter country code. The visitor's IP is sent to this service -- set it empty to switch lookups off
    # (the browser's language region is then used instead).
    ip_geolocation_url: str = "https://ipapi.co/{ip}/country/"
    # Tried when the first lookup fails. Plain 2-letter code or JSON with country / country_code / countryCode.
    ip_geolocation_fallback_url: str = "https://api.country.is/{ip}"
    # Offline IP -> country database (DB-IP Lite, CC BY 4.0 -- needs the attribution link shown on the Find a
    # Room page). Checked BEFORE any online lookup, so the visitor's IP stays on our server. Download/refresh it
    # with `python update_geoip.py`; if the file is missing the online lookups are used instead.
    geoip_database_path: str = "data/geoip/dbip-country-lite.mmdb"
    # Live indicative exchange rates for the price filter (Frankfurter, then open.er-api.com). Off = built-in table.
    fx_live_enabled: bool = True
    fx_live_refresh_hours: int = 12
    password_reset_token_expire_minutes: int = 30

    llm_provider: str = "groq"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    # Failover when Groq is rate limited / down (Google OpenAI-compatible API).
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    # "file" (default) writes emails to dev_mail_outbox/ instead of sending them --
    # safe for every environment that hasn't explicitly opted in. Set to "smtp" in
    # production to actually send mail; see app/core/mailer.py.
    email_provider: str = "file"
    # Phone push alerts for the mobile apps (services/push.py). "off" (default) sends
    # nothing; "expo" sends through Expo's push service (Expo app); "fcm" through
    # Firebase Cloud Messaging (Capacitor Android app); "both" uses each phone's own kind.
    # EXPO_PUSH_ACCESS_TOKEN is optional (only if "enhanced push security" is on for the
    # Expo project) and secret.
    push_provider: str = "off"
    expo_push_access_token: str = ""
    # Firebase: the project id, and the service account key (Firebase console > Project
    # settings > Service accounts > Generate new private key) as a file path or the JSON
    # itself. Secret: keep it out of the repository.
    fcm_project_id: str = ""
    fcm_service_account: str = ""
    email_from: str = "Zoiko Rooms <no-reply@zoikorooms.com>"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    # Implicit TLS (the connection is SSL-wrapped from the first byte, e.g. port
    # 465) rather than STARTTLS (plaintext connection upgraded mid-handshake,
    # e.g. port 587). Mutually exclusive with smtp_use_tls in practice -- set
    # this true for a 465-style provider and smtp_use_tls is then ignored.
    smtp_use_ssl: bool = False
    # ZR-COMMS-EMAIL-001 Section 1.2 sending streams (services/email/streams.py).
    # Blank = send as the stream's display name from email_from's address. Set a
    # stream's own address only once its domain has aligned SPF/DKIM/DMARC.
    email_from_security: str = ""
    email_from_transactions: str = ""
    email_from_money: str = ""
    email_from_trust: str = ""
    email_from_organizations: str = ""
    email_from_marketing: str = ""
    email_reply_to_security: str = ""
    email_reply_to_transactions: str = ""
    email_reply_to_money: str = ""
    email_reply_to_trust: str = ""
    email_reply_to_organizations: str = ""
    email_reply_to_marketing: str = ""

    # Chat SSE rate limiting (requests per window, per authenticated actor).
    chat_rate_limit_max: int = 20
    chat_rate_limit_window_seconds: int = 60

    # ZR-AI-SEARCH-001 Section 8 "Abuse controls": rate-limit bulk searches,
    # repeated source-probing, scraping-style requests and automated attempts
    # to extract external inventory through the external-search routes. Same
    # per-authenticated-actor fixed-window pattern as chat_limiter.
    external_search_rate_limit_max: int = 30
    external_search_rate_limit_window_seconds: int = 60

    # ZR-AI-SEARCH-001 Section 6.1 Tier B licensed listing APIs
    # (services/external_providers.py). A key only makes the adapter callable:
    # listings are fetched only when the source's Source Rights Registry row is
    # ACTIVE + legal/security approved and external.search_fallback is on.
    # RentCast (US, source_id "rentcast"): Foundation plan is 1,000 requests/month.
    rentcast_api_key: str = ""
    # RentCast's Foundation plan: 1,000 requests a month, then a per-request overage fee. The app stops
    # calling it at this many (a margin under 1,000 for manual checks). 0 = no cap.
    rentcast_monthly_request_cap: int = 950
    rentcast_api_url: str = "https://api.rentcast.io/v1/listings/rental/long-term"
    # True = never call RentCast; show the listings typed into rentcast_manual_file instead.
    rentcast_manual_mode: bool = False
    rentcast_manual_file: str = "data/rentcast_manual.json"
    # Rooms a search fetched from a source API are kept in the database this many days and shown again to
    # later searches without a new request (each card says when it was last checked). 0 = off.
    external_listing_cache_days: int = 10
    # A visitor who clicks "interested" on an external room before they have an account leaves an email and phone
    # (with a plain notice) so the request can continue once they sign up. Kept encrypted for this many days, wiped
    # the moment it is linked to their account, and nothing goes to the provider until they sign in and consent.
    external_interest_capture_enabled: bool = True
    external_interest_ttl_days: int = 7
    external_interest_rate_limit_max: int = 10  # captures per visitor address per hour
    # Owner lookup (RentCast /v1/properties, one request per address, same monthly cap as listings).
    # OFF by default: owner names and mailing addresses are personal data and need Legal's sign-off.
    rentcast_owner_lookup_enabled: bool = False
    rentcast_properties_url: str = "https://api.rentcast.io/v1/properties"
    # How long a stored owner answer (including "RentCast has no owner for this address") is reused.
    external_owner_cache_days: int = 30
    # Domain (Australia, source_id "domain_au"): terms require attribution and
    # a link to the original listing, so it is registered for internal
    # opportunities only unless Legal approves masked display.
    domain_api_key: str = ""
    domain_api_url: str = "https://api.domain.com.au/v1/listings/residential/_search"
    # Trade Me (New Zealand, source_id "trademe_nz"), ZR-EXT-API-001 SS4.7: Flatmates search.
    # Its standard developer terms restrict marketing, combining and resale, so this adapter
    # cannot be enabled until a written commercial exception is recorded (set-licence --contract-ref).
    trademe_consumer_key: str = ""
    trademe_consumer_secret: str = ""
    trademe_api_url: str = "https://api.trademe.co.nz/v1/Search/Flatmates.json"
    external_listing_timeout_seconds: float = 8.0
    # ZR-EXT-API-001: the website shows external candidates only when they are room-level
    # (room, bed space, shared room). Whole-property adverts are not rooms (SR-04).
    external_website_room_scope_only: bool = True
    # ZR-EXT-DQ-001 SS1.2 P0 kill switch. RentCast lists whole properties found advertised as active; they are
    # not verified, available rooms. While this is False no RentCast card is shown on the website (the adapter
    # stays available to internal workflows). Turn on only after display rights and disclosure UX are cleared.
    rentcast_public_external_cards_enabled: bool = False
    # ZR-EXT-OC-002 Appendix A: every one of these is FALSE until its prerequisite is met and recorded.
    external_provider_outreach_enabled: bool = False   # source rights + approved market contact policy + suppression
    rentcast_outreach_enabled: bool = False            # RentCast contract/contact rights approved
    partner_onboarding_enabled: bool = False           # identity/KYB, scoped authority and support process released
    renter_prospect_disclosure_enabled: bool = False   # decision point + consent UX + delivery receipts + QA signoff
    partner_secure_inbox_enabled: bool = False         # ABAC, revocation-aware retrieval, security review
    # One initial invitation per counterparty in this many days (SS5.2 proposed cap; not a legal safe harbour).
    external_outreach_contact_cap: int = 1
    # How long a provider's portal session lasts after they open their one-time invitation link.
    provider_session_ttl_hours: int = 24
    # A renter must have signed in this recently to authorize or release a disclosure (step-up, SS9.2).
    step_up_max_age_seconds: int = 600
    external_outreach_cap_window_days: int = 30
    # Outreach message templates Legal has approved (comma separated versions).
    approved_outreach_template_versions: str = "ZR-OUTREACH-2.0,ZR-LISTING-INVITE-1.0"
    # ZR-EXT-DQ-001 SS9.3: Zoiko Rooms charges only its Listing Fee. Any introduction / referral / fee-sharing
    # model for external inventory stays off in every environment until Legal, Finance and the Founder approve it.
    external_partner_fee_sharing_enabled: bool = False
    # ZR-EXT-GATE-003: when on, an external source is shown only while an enabling certification for its exact
    # market and capability exists (default DENY). Off keeps today's behaviour (the source registry and the
    # kill switches alone decide) so nothing disappears before certifications are recorded; turn it on at go-live.
    external_require_certification: bool = False
    # Sign in with Google (OAuth 2.0 web client from Google Cloud Console). Empty = the button reports "not set up".
    # The redirect URI to register with Google is {PUBLIC_API_URL}/api/users/oauth/google/callback.
    # Development only: a Zoiko Rooms server whose public room search the chat asks for external rooms
    # when this one finds none (view only; see services/upstream_rooms.py). Empty = off.
    external_rooms_upstream_url: str = ""

    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    # ZR-EXT-DQ-001 SS7.1: a source's own coordinates and the address geocode may differ by this much before the
    # candidate's location is flagged CONFLICT (a proposed default, to be tuned per market).
    external_location_outlier_meters: int = 500
    # ZR-EXT-DQ-001 SS8.1: a provider's "this room is available" confirmation is only good for this long
    # (a proposed default, tuned from measured false-availability). After it, availability is "not confirmed".
    external_availability_confirmation_ttl_seconds: int = 1800
    # A room that has been advertised longer than this many days is not shown: the longer it has been up, the more
    # likely it has already been taken. The source's "days on market" is topped up by how long ago we fetched it, so
    # a stored room does not look younger than it is. 0 = no limit. The rooms stay stored; they are only not shown.
    external_max_days_on_market: int = 60
    # When True, a room is shown only if we can actually reach someone about it: the advertiser gave an email, or the
    # property records name an owner with a mailing address. OFF by default: owners are found one zip code at a time
    # (about 3 requests per new city) and in testing almost none matched, so it spent requests and showed nothing.
    # With it off, a city search costs 1 request and the owner is looked up only when a customer is interested.
    external_require_reachable: bool = False
    # Owners are found with one property-records request per zip code (up to 500 properties), spent only on rooms that
    # passed every other rule. This is the most requests one search may make for that; the rest stay unchecked (hidden).
    external_owner_precheck_max_requests: int = 3
    # Shared secret for operator-only external-source calls (reconcile). Empty = those routes are off.
    source_operator_token: str = ""
    # E-signature for provider agreements (ZR-PARTNER-001 SS9). Provider-neutral:
    # esign_provider names the adapter ("" = none, nothing is ever sent for signing),
    # esign_api_url / esign_api_key reach it, and esign_webhook_secret verifies the
    # signed callback that is the ONLY thing that can execute an agreement.
    esign_provider: str = ""
    esign_api_url: str = ""
    esign_api_key: str = ""
    esign_webhook_secret: str = ""
    # Partner feed pulls (services/feed_sync.py): UK BLM, US RESO Web API, or
    # Zoiko Rooms' simple CSV/JSON format, configured per registry row.
    partner_feed_timeout_seconds: float = 30.0

    # ZR-AI-SEARCH-001 Section 5.1 "Freshness": a published listing whose
    # availability was last confirmed longer ago than this many days is treated
    # as stale-unknown -- ranked after freshly-confirmed inventory (host
    # reconfirmation via confirm_availability refreshes the stamp).
    availability_freshness_days: int = 7
    # Optional: a listing whose availability was last confirmed longer ago than
    # this many days stops qualifying for search at all (0 = never; stale
    # listings are then only ranked lower). Hosts get a reconfirmation reminder
    # once availability_freshness_days has passed.
    availability_stale_exclude_days: int = 0

    # Login brute-force throttling (attempts per window, per submitted email --
    # deliberately keyed pre-authentication, unlike chat's per-authenticated-actor
    # keying, since the whole point is to slow down guessing before a login ever
    # succeeds).
    login_rate_limit_max: int = 10
    login_rate_limit_window_seconds: int = 60

    # ZR-SUB-003 Section 10: "Rate-limit submission and document workflows."
    # Per-authenticated-actor, same keying discipline as chat above.
    sublet_submit_rate_limit_max: int = 5
    sublet_submit_rate_limit_window_seconds: int = 3600
    sublet_document_rate_limit_max: int = 20
    sublet_document_rate_limit_window_seconds: int = 3600

    # ZR-ENG-CLR-001 Rule 7 / policy key booking.acceptance_hold_duration:
    # once an offer is accepted, the room is held (see services/inventory.py)
    # but the renter must reach a confirmed move-in within this window or the
    # offer expires and the hold is released. Spec default is 24h.
    offer_acceptance_confirmation_hours: int = 24

    # ZR-ENG-CLR-001 Rule 7 / policy key payment.checkout_lock_duration: once
    # both signatures land on an agreement, the renter has this long to clear
    # the initial rent+deposit obligations before the checkout session expires
    # (see services/booking_expiry.py). Spec default is 30 minutes.
    payment_checkout_lock_minutes: int = 30
    # Rent is paid to the host directly (bank transfer/UPI/cash), which can
    # take days -- so once both sides sign, the room stays held this long for
    # the host to mark the deposit and first rent received, instead of the
    # 30-minute card-checkout lock above.
    direct_payment_confirmation_hold_days: int = 7
    # The in-process scheduler (app/main.py -> services/scheduled_jobs.py):
    # monthly rent creation, due/overdue status and reminders, booking
    # expiry. Safe with several servers (a Postgres advisory lock lets one
    # run at a time). Tests turn it off.
    scheduler_enabled: bool = True
    scheduler_interval_minutes: int = 60
    # Days a renter-recorded payment can wait before the host is reminded
    # to confirm (or question) it.
    payment_confirmation_reminder_days: int = 3
    # Anonymous public assistant. Shared Postgres-backed bucket keyed by hashed
    # client IP, fixed window (requests per IP per window).
    public_assistant_rate_limit_max: int = 10
    public_assistant_rate_limit_window_seconds: int = 60
    # Anonymous room search for the marketing website (routes/public_room_search.py).
    # Per visitor; the website's server identifies visitors with a hashed id and
    # authenticates with PUBLIC_SEARCH_SERVICE_TOKEN. Empty token = only direct,
    # per-IP calls are accepted.
    public_room_search_rate_limit_max: int = 10
    public_room_search_rate_limit_window_seconds: int = 60
    public_search_service_token: str = ""

    # ZR-PAY-CFG-001 Section 9: Zoiko Rooms collects its own Listing Fee only.
    # Rent and deposits go directly from renter to the verified recipient;
    # Zoiko never collects, holds, escrows, settles or pays out rental money,
    # and never takes a commission on rent. Every capability below is OFF and
    # a production deployment refuses to boot if any is switched on (see
    # _validate_production). Code paths behind them stay in the codebase but
    # are blocked by services/payment_boundary.py. There is deliberately no
    # setting for a rental commission at all -- it cannot be enabled.
    rent_collection_enabled: bool = False
    deposit_collection_enabled: bool = False
    host_payouts_enabled: bool = False
    escrow_enabled: bool = False
    wallet_enabled: bool = False
    split_settlement_enabled: bool = False
    # Zoiko Rooms Payment Model: renters (and sublet tenants) pay rent and
    # deposits straight to the entitled payee by bank transfer, UPI or cash.
    # Zoiko Rooms has no card / Stripe rail for rent -- Stripe is used for the
    # Listing Fee only.

    # Fail-closed rules for the Listing Fee (no approved ACTIVE price = no
    # publication) and for payment instructions (no verified PAYMENT_RECEIPT
    # authority = no instructions). On everywhere by default; only the legacy
    # test suite turns them off for tests that predate these rules.
    listing_fee_fail_closed: bool = True
    # A paid listing still unpublished after this many hours is refunded in
    # full. 0 turns automatic refunds off.
    listing_fee_auto_refund_after_hours: int = 24
    # Paid but not live for this long alerts the host and super admins.
    listing_fee_stuck_alert_minutes: int = 5
    # How often publish retries, alerts, refunds and expiry run.
    listing_fee_job_interval_seconds: int = 60
    payment_receipt_authority_required: bool = True

    @property
    def email_site_url(self) -> str:
        """Base address for links written into emails, no trailing slash.

        Always the live site (app.zoikorooms.com), in every environment -- an email is read away from the
        machine that sent it, so a localhost link is never useful. Only an explicit PUBLIC_SITE_URL that is a
        public https address (e.g. a staging site) overrides it; FRONTEND_URL is never used for emails."""
        url = self.public_site_url.strip().rstrip("/")
        if url.startswith("https://") and "localhost" not in url and "127.0.0.1" not in url:
            return url
        return PRODUCTION_SITE_URL

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() == "production"

    def _stripe_production_problems(self) -> list[str]:
        """Real Stripe is on, so both webhook endpoints it actually uses must
        verify signatures, and Connect onboarding must hand hosts back to the
        real site. Without a secret, listing-fee refunds and rent paid after
        the customer closes the tab never land, and host account status only
        moves when the host clicks 'Refresh status'. The legacy
        /payments/stripe/webhook (Zoiko-custody rent) is not checked -- that
        flow is off by RENT_COLLECTION_ENABLED=false.

        Enforced (boot refused) only for a live-mode key. While production
        still runs on a Stripe test-mode key, the same gaps are only logged,
        so a test deployment boots with its webhooks not yet registered."""
        gaps: list[str] = []
        if not (self.stripe_listing_fee_webhook_secret or self.stripe_webhook_secret):
            gaps.append("STRIPE_LISTING_FEE_WEBHOOK_SECRET (or STRIPE_WEBHOOK_SECRET) must be set when STRIPE_SECRET_KEY is")
        # Stripe sends a paying host back here whenever the browser's Origin
        # isn't one of the allowed CORS origins.
        if not self.frontend_url.startswith("https://") or "localhost" in self.frontend_url:
            gaps.append("FRONTEND_URL must be the public https:// site -- Stripe Checkout returns paying hosts to it")

        if self.stripe_secret_key.startswith(("sk_live_", "rk_live_")):
            return gaps

        import logging

        logger = logging.getLogger("uvicorn.error")
        logger.warning("STRIPE_SECRET_KEY is a test-mode key in production -- no real charges will be made")
        for gap in gaps:
            logger.warning("stripe (test mode, not enforced): %s", gap)
        return []

    @field_validator("identity_default_provider", mode="before")
    @classmethod
    def _identity_provider_is_always_face_match(cls, _value):
        """Face match is the only identity provider. An old server .env that still says IDENTITY_DEFAULT_PROVIDER=veriff
        must not stop the app from booting (it did: production refused to start and the deploy failed)."""
        return "face_match"

    @field_validator("google_maps_api_key", "mapbox_access_token",
                     "here_api_key", "public_search_service_token", "source_operator_token", "trademe_consumer_key", "trademe_consumer_secret", "rentcast_api_key", "domain_api_key",
                     "esign_api_key", "esign_webhook_secret", "google_oauth_client_id", "google_oauth_client_secret", mode="before")
    @classmethod
    def _strip_secret(cls, value):
        """Stray whitespace around a key (e.g. in .env) is never part of it;
        a blank-only value means "not configured"."""
        return value.strip() if isinstance(value, str) else value

    @field_validator("email_provider", mode="before")
    @classmethod
    def _normalize_email_provider(cls, value):
        """"SMTP", " smtp " etc. mean smtp. Anything other than file/smtp is a typo
        that would otherwise silently fall back to the file outbox and send nothing."""
        normalized = (value or "file").strip().lower() if isinstance(value, str) else value
        if normalized not in ("file", "smtp"):
            raise ValueError(f'EMAIL_PROVIDER must be "file" or "smtp", got {value!r}')
        return normalized

    @model_validator(mode="after")
    def _validate_production(self) -> "Settings":
        if not self.is_production:
            return self
        problems: list[str] = []
        # With EMAIL_PROVIDER=file every email (signup confirmation, password
        # reset, alerts...) is written to the server's dev_mail_outbox/ and
        # reported as delivered -- users silently receive nothing.
        if self.email_provider != "smtp":
            problems.append('EMAIL_PROVIDER must be "smtp" in production -- "file" never sends email to users')
        elif not (self.smtp_host and self.smtp_username and self.smtp_password):
            problems.append("SMTP_HOST, SMTP_USERNAME and SMTP_PASSWORD must be set when EMAIL_PROVIDER=smtp")
        if not self.cookie_secure:
            problems.append("COOKIE_SECURE must be true in production")
        if not self.jwt_secret or self.jwt_secret.strip().lower() in PLACEHOLDER_JWT_SECRETS:
            problems.append("JWT_SECRET is unset or is a known placeholder")
        if self.jwt_secret and len(self.jwt_secret) < 32:
            problems.append("JWT_SECRET is shorter than 32 characters")
        if not self.seed_admin_password or self.seed_admin_password.strip().lower() in PLACEHOLDER_PASSWORDS:
            problems.append("SEED_ADMIN_PASSWORD is unset or is a known placeholder")
        if len(self.seed_admin_password) < 12:
            problems.append("SEED_ADMIN_PASSWORD is shorter than 12 characters")
        if not self.field_encryption_key or self.field_encryption_key.strip() in PLACEHOLDER_FIELD_ENCRYPTION_KEYS:
            problems.append("FIELD_ENCRYPTION_KEY is unset or is the known placeholder")
        else:
            from cryptography.fernet import Fernet

            try:
                Fernet(self.field_encryption_key.encode("utf-8"))
            except Exception:
                problems.append("FIELD_ENCRYPTION_KEY is not a valid Fernet key")
        for flag in RENTAL_MONEY_MOVEMENT_FLAGS:
            if getattr(self, flag):
                problems.append(f"{flag.upper()} must be false -- Zoiko Rooms never moves rental money (ZR-PAY-CFG-001)")
        if self.external_partner_fee_sharing_enabled:
            problems.append("EXTERNAL_PARTNER_FEE_SHARING_ENABLED must be false until Legal, Finance and the Founder approve it (ZR-EXT-DQ-001 SS9.3)")
        if self.google_oauth_client_id or self.google_oauth_client_secret:
            # Sign in with Google: Google only sends people back to a registered https address, and the person is sent on
            # to the site afterwards, so both must be the real public https addresses.
            if not (self.google_oauth_client_id and self.google_oauth_client_secret):
                problems.append("GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET must both be set (or both empty)")
            for name, value in (("PUBLIC_API_URL", self.public_api_url), ("FRONTEND_URL", self.frontend_url)):
                if not value.startswith("https://") or "localhost" in value:
                    problems.append(f"{name} must be the public https:// address when Sign in with Google is on")
        if self.stripe_secret_key:
            problems.extend(self._stripe_production_problems())
        else:
            # Without a key every Listing Fee checkout completes as SUCCEEDED
            # (with a receipt) and nothing is charged -- a free publication gate.
            problems.append("STRIPE_SECRET_KEY must be set in production (a test-mode sk_test_ key is allowed)")
        if not self.listing_fee_fail_closed:
            problems.append("LISTING_FEE_FAIL_CLOSED must be true in production")
        if not self.payment_receipt_authority_required:
            problems.append("PAYMENT_RECEIPT_AUTHORITY_REQUIRED must be true in production")
        problems.extend(self._identity_production_problems())
        configured_site = (self.public_site_url.strip() or self.frontend_url)
        if not configured_site.startswith("https://") or "localhost" in configured_site:
            # Not fatal (the site still runs), but every button in every email -- confirm
            # email, reset password, "choose your path" -- would point at a dead address.
            import logging

            logging.getLogger("uvicorn.error").warning(
                "PUBLIC_SITE_URL / FRONTEND_URL is not a public https address in production -- email buttons are "
                "using %s instead. Set PUBLIC_SITE_URL to make this explicit.",
                PRODUCTION_SITE_URL,
            )
        if problems:
            raise ValueError(
                "Refusing to boot in production due to insecure configuration:\n- " + "\n- ".join(problems)
            )
        return self

    def _identity_production_problems(self) -> list[str]:
        """Identity (face match) settings that must be right before production traffic."""
        problems = []
        if not (0.0 < self.face_match_fail < self.face_match_pass < 1.0):
            problems.append("FACE_MATCH_FAIL must be above 0 and below FACE_MATCH_PASS, which must be below 1")
        return problems

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
