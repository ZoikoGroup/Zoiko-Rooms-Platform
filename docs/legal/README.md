# Provider agreement (Referral Services Agreement)

Source: ZR-PARTNER-001 section 5 (clauses 1-20) and section 6 (Schedule A).
Code: `backend/app/services/provider_agreement_text.py` (template, v1.0), signing in
`backend/app/services/agreement_signing.py`.

The clauses are copied from the approved draft; the only changes are filling that
document's own placeholders and stating clause 6 for the one approved model today
(no referral fee; only the ordinary Listing Fee). Change the wording only by
bumping `TEMPLATE_VERSION`.

## What Legal supplies per market

`provider-agreement-schedule-a.example.json` lists the nine Schedule A fields only
Legal / local counsel can complete (governing law, dispute route, liability and
insurance, incident notice period, privacy roles and retention, effective date and
termination, approval evidence, the Zoiko entity details, market and services).
Copy it, replace every bracketed value, then load it:

    python setup_external_sources.py set-schedule GB --file gb-schedule.json

A value that is empty or still wrapped in `[brackets]` is rejected, and an
agreement is never sent for a market whose Schedule A is incomplete.

## Signing

Set `ESIGN_PROVIDER=internal` for in-house signing (the provider signs on Zoiko
Rooms' own page; the evidence is a signed emailed link, the exact text hash, a typed
full legal name, explicit acceptance, time, IP and browser). Or set it to `http` with
`ESIGN_API_URL` / `ESIGN_API_KEY` to use an outside vendor. Whether a simple
e-signature is enforceable in a market is Legal's call; switching to a vendor changes
nothing else.
