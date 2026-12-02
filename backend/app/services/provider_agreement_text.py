"""Text of the Zoiko Rooms provider "Referral Services Agreement"
(ZR-PARTNER-001 section 5) with its Schedule A (section 6).

LEGAL CONTENT: clauses 1-20 are copied from the approved ZR-PARTNER-001 draft.
The only edits are filling that document's own bracketed placeholders from
approved inputs (the market legal pack and its Schedule A) and clause 6, which
is stated for the only commercial model approved today: no fee beyond the
ordinary Listing Fee under ZR-PAY-CFG-001. Do not paraphrase this text; bump
TEMPLATE_VERSION when it changes so every agreement records exactly which
wording it was produced from.

The source document says this is "a structured draft for review and
localization, not an executable finalized agreement". The localization is
therefore data, not code: Schedule A comes from the market pack
(``agreement_schedule``) and an agreement is never sent for a market whose
Schedule A is incomplete or still holds a bracketed placeholder.
"""

from __future__ import annotations

import hashlib

TEMPLATE_ID = "ZR-PARTNER-AGR"
TEMPLATE_VERSION = "1.0"
TEMPLATE_TITLE = "Referral Services Agreement"

# Schedule A fields only Legal / local counsel can supply, per market
# (ZR-PARTNER-001 section 6). Fee rows are not here: no fee is approved.
SCHEDULE_REQUIRED: dict[str, str] = {
    "zoiko_entity_details": "Zoiko contracting entity: legal name, company number, billing and tax registration",
    "market_services": "Market and services: country, state, city, room category, eligible introduction type",
    "governing_law": "Governing law",
    "dispute_route": "Dispute route, venue, notices and any valid arbitration, with mandatory consumer protections",
    "liability_and_insurance": "Liability limits, indemnities and professional insurance (never excluding what law forbids)",
    "incident_notice_period": "Period for notifying incidents affecting shared renter information",
    "privacy_roles_and_retention": "Controller roles, privacy notice, field scope, deletion and cross-border transfer",
    "effective_and_termination": "Contract effective date, sunset and surviving rights",
    "approval_evidence": "Approval evidence: commercial reference, legal advice ID, tax mapping, signatories",
}

# (number, title, text). {zoiko} {provider} {incident} are the only placeholders.
CLAUSES: list[tuple[int, str, str]] = [
    (1, "Parties and authority",
     "This Referral Services Agreement is entered into by {zoiko} (“Zoiko”) and {provider} "
     "(“Provider”). Each warrants that the individual signing has authority to bind that entity and that all "
     "relevant professional permits and real estate/letting licenses are current and documented."),
    (2, "Purpose and limited scope",
     "Zoiko may identify a prospective renter interested in a specified room and, following acceptance of this "
     "Agreement and verification, facilitate one or more documented introductions. Nothing here transfers ownership, "
     "grants exclusive letting rights by default, or makes Zoiko landlord, property manager, escrow agent, broker or "
     "rent recipient unless a separate licensed instrument expressly and lawfully authorizes such status."),
    (3, "Territory and services",
     "The services are restricted to the territories, property categories, customer types and approved source rights "
     "set out in Schedule A. Provider shall not use any introduction outside the allowed case and territory."),
    (4, "Supply, availability and listing rights",
     "Provider warrants that it has a present right to advertise and transact for the particular room, with "
     "ownership/agency/sublet evidence, and that all information supplied is materially accurate and current. "
     "Provider must notify Zoiko promptly of any withdrawal or change to availability."),
    (5, "Mandatory verification",
     "Provider shall submit reasonable entity, identity, address, ownership, agency and subletting documentation "
     "before prospect details are provided. Zoiko may reject, suspend or reverify a Provider without refund where "
     "deception or serious noncompliance is suspected."),
    (6, "Fee schedule and event definition",
     "No fee is payable by Provider under this Agreement. Any referral or service fee would require a separate "
     "written amendment signed by both parties after formal approval by Zoiko. No fee is presumed from a "
     "conversation, view, lead discovery, introduction attempt or unverified tenancy. If Provider lists a room "
     "through Zoiko’s ordinary listing checkout, the Listing Fee published for that market applies to that "
     "listing only."),
    (7, "No prohibited charges to renters",
     "Neither party shall impose, pass through or disguise unlawful tenant charges. Fees payable under this "
     "Agreement are Provider obligations only unless separate local law and consumer disclosures explicitly permit "
     "an alternative."),
    (8, "No rent handling",
     "Zoiko shall not receive, hold, settle, split or disburse rent, deposits or holding payments. The parties "
     "shall not provide instructions that make Zoiko the payment recipient. Provider retains its independent legal "
     "duties for tenancy funds."),
    (9, "Renter data and disclosure",
     "Zoiko shall disclose only the fields and purposes explicitly authorized by the renter and applicable law, "
     "through a secure case. Provider shall not repurpose information for unrelated marketing, data resale, "
     "profiling or distribution, and shall delete/return it under approved retention terms."),
    (10, "Controlled referrals and non-circumvention",
     "The parties shall record referral case IDs and reasonably cooperate in attributing a resulting transaction "
     "during the lawful and proportionate period stated in Schedule A. This clause does not prohibit lawful "
     "independent consumer searches, restrict unavoidable statutory rights or falsely grant exclusivity over "
     "public property information."),
    (11, "Communication and representation",
     "Provider shall accurately identify itself, comply with unsolicited marketing and fair housing laws, respond "
     "professionally, and not represent that a room is verified, guaranteed, exclusive, or available without "
     "evidence."),
    (12, "Discrimination and safety",
     "Provider shall comply with applicable fair housing, accessibility, anti-discrimination, safeguarding and "
     "licensing standards and cooperate with fraud prevention and reasonable incident investigation."),
    (13, "Fees, taxes and invoicing",
     "Invoices, currencies, tax classification, payment date and dispute window are set out in Schedule A and "
     "invoiced only through an approved billing entity. Any tax withholding, VAT/GST, refunds or credit notes will "
     "follow the market legal/tax schedule."),
    (14, "Audit, evidence and cooperation",
     "Provider shall maintain evidence sufficient to substantiate accepted introductions and any charge-trigger "
     "event, subject to lawful data minimization, and reasonably cooperate in disputes, charge reversals and "
     "regulatory inquiries."),
    (15, "Confidentiality and intellectual property",
     "Each party will protect confidential data, not republish third-party listing assets contrary to rights, and "
     "use Zoiko branding only under written brand permissions. Source rights and property IP remain with their "
     "owners."),
    (16, "Security and incidents",
     "Provider shall use reasonable security controls, restrict staff access, promptly notify Zoiko of incidents "
     "affecting shared renter information within {incident}, and cooperate on data subject requests and breach "
     "notifications."),
    (17, "Suspension and termination",
     "Either party may terminate in accordance with Schedule A. Zoiko may suspend immediately for identity fraud, "
     "rights violations, unlawful fee demands, harassment, discrimination, revoked authority or material security "
     "risk. Termination blocks new prospect disclosure."),
    (18, "Liability and insurance",
     "Liability limits, indemnities, professional insurance and required consumer safeguards are set out in "
     "Schedule A. No limitation may exclude liabilities that cannot legally be excluded."),
    (19, "Dispute resolution and governing law",
     "Governing law, venue, notices, arbitration (if valid), mandatory consumer protections and "
     "jurisdiction-specific rules are set out in Schedule A."),
    (20, "Entire agreement / amendment",
     "This Agreement, market schedules, approved data-sharing terms and verified signatures comprise the "
     "agreement. No onboarding pop-up, search result or engineering configuration shall silently vary the signed "
     "economic terms."),
]


def is_placeholder(value: object) -> bool:
    """A Schedule A value that is empty or still a bracketed template placeholder."""
    text = str(value or "").strip()
    return not text or (text.startswith("[") and text.endswith("]"))


def missing_schedule_fields(schedule: dict | None) -> list[str]:
    s = schedule or {}
    return [k for k in SCHEDULE_REQUIRED if is_placeholder(s.get(k))]


def render(
    *, zoiko_entity: str, provider_label: str, market: str, terms_version: str,
    schedule: dict, lead_protection_days: int | None,
) -> str:
    """The full agreement text a provider is shown and signs. Raises when
    Schedule A is incomplete, so an unfinished agreement can never be produced."""
    missing = missing_schedule_fields(schedule)
    if missing:
        raise ValueError(f"Schedule A incomplete: {', '.join(missing)}")
    fill = {"zoiko": zoiko_entity, "provider": provider_label, "incident": schedule["incident_notice_period"]}
    lines = [
        f"{TEMPLATE_TITLE.upper()}",
        f"Document {TEMPLATE_ID} · template v{TEMPLATE_VERSION} · market terms v{terms_version} · market {market}",
        "",
        "Mandatory law applicable to the room and the parties prevails over any inconsistent term.",
        "",
    ]
    for number, title, text in CLAUSES:
        lines += [f"{number}. {title}", text.format(**fill), ""]
    lines += [
        "SCHEDULE A — MARKET DEAL SHEET",
        f"Zoiko contracting entity: {schedule['zoiko_entity_details']}",
        f"Provider entity / professional license: as stated by the signatory below and verified under clause 5",
        f"Market and services: {schedule['market_services']}",
        "Referral/service model: Provider joins as an ordinary paying lister (claim and list); no referral fee",
        "Fee rate or amount and currency: Not applicable. No referral or service fee is approved or payable",
        "Chargeable event: Not applicable",
        "No-charge / refund / cancellation rules: Not applicable (no fee)",
        "Invoice / payment timing: Not applicable (no fee); the Listing Fee follows ordinary listing checkout",
        f"Protected referral period: {lead_protection_days} days from introduction, to the extent lawful and enforceable"
        if lead_protection_days else "Protected referral period: none",
        f"Privacy / data role and retention: {schedule['privacy_roles_and_retention']}",
        f"Liability and insurance: {schedule['liability_and_insurance']}",
        f"Incident notification period: {schedule['incident_notice_period']}",
        f"Governing law: {schedule['governing_law']}",
        f"Dispute route: {schedule['dispute_route']}",
        f"Contract effective / termination: {schedule['effective_and_termination']}",
        f"Approval evidence: {schedule['approval_evidence']}",
    ]
    return "\n".join(lines)


def document_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
