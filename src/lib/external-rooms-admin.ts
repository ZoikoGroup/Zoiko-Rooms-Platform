import { ApiError } from "@/lib/api-client";
import type { RoomCardData } from "@/components/user/ExternalRoomCard";

/**
 * Admin screen for the external rooms we hold (everything stored about them) and the list-your-room
 * invitation an admin sends by button. Nothing here is available to a renter.
 */

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type Json = Record<string, unknown>;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      credentials: "include",
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    throw new ApiError(0, "Server disconnected. Please make sure the backend is running and try again.");
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as Json;
    const detail = body.detail;
    throw new ApiError(res.status, typeof detail === "string" ? detail : `Request failed with ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export interface StoredOwner {
  names: string[];
  ownerType: string | null;
  mailingAddress: string | null;
  ownerOccupied: boolean | null;
  fetchedAt: string | null;
}

export interface InvitationPreview {
  subject: string;
  heading: string;
  bodyLines: string[];
  ctaLabel: string;
  templateVersion: string;
  canSend: boolean;
  blockedReasons: string[];
  to: string | null;
}

const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
// -- customers who showed interest in an external room ------------------------------------------------

export type InterestStage = "WAITING_SIGNUP" | "SIGNED_UP" | "REQUESTED";

export interface InterestRoom extends RoomCardData {
  sourceId: string;
  exactAddress: string | null;
  providerName: string | null;
  providerContact: string | null;
  sourceUrl: string | null;
}

export interface OwnerState {
  /** We have already asked the source about this room (a "no owner on record" answer counts). */
  checked: boolean;
  owner: StoredOwner | null;
}

/** ZR-EXT-OC-002 D02-02: can we lawfully reach the provider of this room? UNRESOLVED is a valid end state, not a gap to fill. */
export interface ContactResolution {
  state: "CONTACT_AVAILABLE" | "CONTACT_BLOCKED" | "CONTACT_UNRESOLVED";
  reason: string | null;
  reasonText: string | null;
  nextStep: string | null;
  ownerChecked: boolean;
  ownerRecordOnly: boolean;
}

/** Is the room's location genuine? GENUINE needs the address to match the map AND the provider to confirm it. */
export type LocationVerdict = "GENUINE" | "NOT_GENUINE" | "ADDRESS_FOUND" | "CANNOT_CONFIRM" | "NOT_CHECKED";

export interface LocationAnswer {
  verdict: LocationVerdict;
  text: string;
  /** False for a customer who has not signed up yet: the answer is shown but not stored. */
  saved: boolean;
}

/** Is the room available for rent? A source's "active" listing is only an advert: only the owner can confirm. */
export interface AvailabilityAnswer {
  state: "CONFIRMED_BY_OWNER" | "ADVERTISED" | "UNAVAILABLE" | "UNKNOWN";
  text: string;
}

/** What the source said when asked again about this one room. It can only rule a room out, never confirm it. */
export interface SourceRecheck {
  status: "ACTIVE" | "INACTIVE" | "NOT_FOUND" | "DISABLED" | "NOT_CONFIGURED" | "NOT_ALLOWED" | "BUDGET_EXHAUSTED" | "SOURCE_UNAVAILABLE" | "ERROR" | "WRONG_SOURCE";
  text: string;
  requestMade: boolean;
  /** False when there is no stored candidate to update (a customer who has not signed up). */
  saved: boolean;
  availability: AvailabilityAnswer;
}

export interface SourcingRoom {
  roomKey: string;
  area: string | null;
  roomType: string | null;
  interested: number;
  waitingSignup: number;
  reason: string | null;
  ownerChecked: boolean;
}

/** Contact completeness over distinct interested rooms: four levels, reported separately. null = nothing to measure. */
export interface ContactCoverage {
  distinctRooms: number;
  rawSourceContact: number;
  reachableEmailContact: number;
  legallyUsableContact: number;
  unresolved: number;
  ownerRecordOnly: number;
}

export interface SourcingSummary {
  queue: SourcingRoom[];
  coverage: ContactCoverage;
}

export interface InterestEntry {
  key: string;
  availability: AvailabilityAnswer;
  location: LocationAnswer;
  contact: ContactResolution;
  stage: InterestStage;
  createdAt: string;
  outreachStatus: string | null;
  customer: { name: string | null; email: string | null; phone: string | null };
  /** What the customer chose to share with the provider (only once they have made a request). */
  consent: { message: string | null; fields: string[]; details: Record<string, string> };
  room: InterestRoom;
  owner: OwnerState;
  invitation: { status: string; sentAt: string } | null;
  emailInvite: { canSend: boolean; blockedReasons: string[]; to: string | null };
  letter: { canPrepare: boolean; blockedReasons: string[] };
  /** Set once nobody could be reached about the room and the customer was told. */
  outcome: { status: string; decidedAt: string; notifiedAt: string | null; notifyStatus: string } | null;
  /** Why the room cannot be marked unreachable now (empty = it can). */
  unreachableBlockedReasons: string[];
}

export interface OwnerLookupInfo {
  /** The switch is on and a source key is set. */
  enabled: boolean;
  /** Requests the app has counted against the source this month, and the most it will make. */
  used: number;
  cap: number;
}

function toLookupInfo(raw: unknown): OwnerLookupInfo {
  const r = (raw ?? {}) as Json;
  return { enabled: r.enabled === true, used: Number(r.used ?? 0), cap: Number(r.cap ?? 0) };
}

function toOwner(o: Json | null): StoredOwner | null {
  if (!o) return null;
  return {
    names: Array.isArray(o.names) ? (o.names as unknown[]).map(String) : [],
    ownerType: str(o.owner_type),
    mailingAddress: str(o.mailing_address),
    ownerOccupied: typeof o.owner_occupied === "boolean" ? o.owner_occupied : null,
    fetchedAt: str(o.fetched_at),
  };
}

function toOwnerState(raw: unknown): OwnerState {
  const r = (raw ?? {}) as Json;
  return { checked: r.checked === true, owner: toOwner((r.owner as Json | null) ?? null) };
}

function toInterest(raw: Json): InterestEntry {
  const room = (raw.room ?? {}) as Json;
  const customer = (raw.customer ?? {}) as Json;
  const consent = (raw.consent ?? {}) as Json;
  const email = (raw.email_invite ?? {}) as Json;
  const letter = (raw.letter ?? {}) as Json;
  const inv = raw.invitation as Json | null;
  const priceMinor = num(room.advertised_price_minor);
  const weekly = room.price_period === "WEEK";
  const photos = Array.isArray(room.image_urls) ? (room.image_urls as unknown[]).filter((u): u is string => typeof u === "string") : [];
  return {
    key: String(raw.key ?? ""),
    stage: (["WAITING_SIGNUP", "SIGNED_UP", "REQUESTED"].includes(String(raw.stage)) ? raw.stage : "SIGNED_UP") as InterestStage,
    createdAt: String(raw.created_at ?? ""),
    outreachStatus: str(raw.outreach_status),
    customer: { name: str(customer.name), email: str(customer.email), phone: str(customer.phone) },
    consent: {
      message: str(consent.message),
      fields: Array.isArray(consent.consent_fields) ? (consent.consent_fields as unknown[]).map(String) : [],
      details: Object.fromEntries(
        Object.entries((consent.lead_details ?? {}) as Json).map(([k, v]) => [k, String(v)]),
      ),
    },
    room: {
      sourceId: String(room.source_id ?? ""),
      locationCity: str(room.city),
      locationRegion: null,
      locationCountry: str(room.country),
      rentMonthly: priceMinor == null ? null : Math.round(((priceMinor / 100) * (weekly ? 52 : 12)) / 12),
      rentIsFrom: false,
      currency: str(room.currency),
      roomType: str(room.room_type),
      availabilityText: null,
      freshness: null,
      roomDetails: {
        bedrooms: num(room.bedrooms),
        bathrooms: num(room.bathrooms),
        squareFeet: num(room.square_feet),
        yearBuilt: num(room.year_built),
        daysOnMarket: num(room.days_on_market),
        scope: null,
        photos,
      },
      exactAddress: str(room.exact_address),
      providerName: str(room.provider_name),
      providerContact: str(room.provider_contact),
      sourceUrl: str(room.source_url),
    },
    owner: toOwnerState(raw.owner),
    contact: toContact(raw.contact),
    location: toLocation(raw.location),
    availability: toAvailability(raw.availability),
    invitation: inv ? { status: String(inv.status ?? ""), sentAt: String(inv.sent_at ?? "") } : null,
    emailInvite: {
      canSend: email.can_send === true,
      blockedReasons: Array.isArray(email.blocked_reasons) ? (email.blocked_reasons as unknown[]).map(String) : [],
      to: str(email.to),
    },
    outcome: raw.outcome ? { status: String((raw.outcome as Json).status ?? ''), decidedAt: String((raw.outcome as Json).decided_at ?? ''), notifiedAt: str((raw.outcome as Json).notified_at), notifyStatus: String((raw.outcome as Json).notify_status ?? '') } : null,
    unreachableBlockedReasons: Array.isArray(raw.unreachable_blocked_reasons) ? (raw.unreachable_blocked_reasons as unknown[]).map(String) : [],
    letter: {
      canPrepare: letter.can_prepare === true,
      blockedReasons: Array.isArray(letter.blocked_reasons) ? (letter.blocked_reasons as unknown[]).map(String) : [],
    },
  };
}

function toAvailability(value: unknown): AvailabilityAnswer {
  const a = (value && typeof value === "object" ? value : {}) as Json;
  const state = String(a.state ?? "UNKNOWN");
  return {
    state: (["CONFIRMED_BY_OWNER", "ADVERTISED", "UNAVAILABLE", "UNKNOWN"].includes(state) ? state : "UNKNOWN") as AvailabilityAnswer["state"],
    text: String(a.text ?? "We cannot tell whether this room is available. Only the owner can confirm it."),
  };
}

const VERDICTS: LocationVerdict[] = ["GENUINE", "NOT_GENUINE", "ADDRESS_FOUND", "CANNOT_CONFIRM", "NOT_CHECKED"];

function toLocation(value: unknown): LocationAnswer {
  const l = (value && typeof value === "object" ? value : {}) as Json;
  const verdict = String(l.verdict ?? "NOT_CHECKED") as LocationVerdict;
  return {
    verdict: VERDICTS.includes(verdict) ? verdict : "NOT_CHECKED",
    text: String(l.text ?? "The location has not been checked yet."),
    saved: l.saved !== false,
  };
}

/** Ask the source about this entry's room again (ONE request). A withdrawn room is taken down. */
export async function recheckInterestWithSource(key: string): Promise<{ recheck: SourceRecheck; info: OwnerLookupInfo }> {
  const raw = await request<Json>(`${interestPath(key)}/source-recheck`, { method: "POST", body: JSON.stringify({ confirm: true }) });
  const r = (raw.recheck && typeof raw.recheck === "object" ? raw.recheck : {}) as Json;
  return {
    recheck: {
      status: String(r.status ?? "ERROR") as SourceRecheck["status"],
      text: String(r.text ?? "The source did not give a usable answer. Nothing was changed."),
      requestMade: r.request_made === true,
      saved: r.saved !== false,
      availability: toAvailability(r.availability),
    },
    info: toLookupInfo(raw.owner_lookup),
  };
}

/** Run the map check for this entry's room now (one map request) and get the plain-language answer. */
export async function checkInterestLocation(key: string): Promise<LocationAnswer> {
  const raw = await request<Json>(`${interestPath(key)}/location-check`, { method: "POST", body: JSON.stringify({ confirm: true }) });
  return toLocation(raw.location);
}

function toContact(value: unknown): ContactResolution {
  const c = (value && typeof value === "object" ? value : {}) as Json;
  const state = String(c.state ?? "CONTACT_UNRESOLVED");
  return {
    state: (["CONTACT_AVAILABLE", "CONTACT_BLOCKED", "CONTACT_UNRESOLVED"].includes(state) ? state : "CONTACT_UNRESOLVED") as ContactResolution["state"],
    reason: str(c.reason),
    reasonText: str(c.reason_text),
    nextStep: str(c.next_step),
    ownerChecked: c.owner_checked === true,
    ownerRecordOnly: c.owner_record_only === true,
  };
}

function toSourcing(value: unknown): SourcingSummary {
  const s = (value && typeof value === "object" ? value : {}) as Json;
  const cov = (s.coverage && typeof s.coverage === "object" ? s.coverage : {}) as Json;
  return {
    queue: (Array.isArray(s.queue) ? (s.queue as Json[]) : []).map((q) => ({
      roomKey: String(q.room_key ?? ""), area: str(q.area), roomType: str(q.room_type),
      interested: Number(q.interested ?? 0), waitingSignup: Number(q.waiting_signup ?? 0),
      reason: str(q.reason), ownerChecked: q.owner_checked === true,
    })),
    coverage: {
      distinctRooms: Number(cov.distinct_rooms ?? 0), rawSourceContact: Number(cov.raw_source_contact ?? 0),
      reachableEmailContact: Number(cov.reachable_email_contact ?? 0), legallyUsableContact: Number(cov.legally_usable_contact ?? 0),
      unresolved: Number(cov.unresolved ?? 0), ownerRecordOnly: Number(cov.owner_record_only ?? 0),
    },
  };
}

const interestPath = (key: string) => `/api/admin/external-interests/${encodeURIComponent(key)}`;

/** Every customer who showed interest in an external room, with the room, owner and invitation options. */
export async function listInterests(signal?: AbortSignal): Promise<{ interests: InterestEntry[]; ownerLookup: OwnerLookupInfo; sourcing: SourcingSummary }> {
  const raw = await request<Json>("/api/admin/external-interests", { signal });
  return {
    interests: (Array.isArray(raw.interests) ? (raw.interests as Json[]) : []).map(toInterest),
    ownerLookup: toLookupInfo(raw.owner_lookup),
    sourcing: toSourcing(raw.sourcing),
  };
}

export type OwnerLookupStatus =
  | "FOUND" | "NOT_FOUND" | "CACHED_FOUND" | "CACHED_NOT_FOUND" | "DISABLED" | "NOT_CONFIGURED"
  | "NO_ADDRESS" | "NOT_ALLOWED" | "BUDGET_EXHAUSTED" | "ERROR";

export interface OwnerLookupResult {
  status: OwnerLookupStatus;
  /** True only when a request to the source was actually made (it uses one of the month's allowance). */
  requestMade: boolean;
  reasons: string[];
  owner: OwnerState;
  info: OwnerLookupInfo;
}

/** What each answer means, in plain words. */
export function ownerStatusText(status: OwnerLookupStatus, reasons: string[] = []): string {
  switch (status) {
    case "FOUND": return "Owner found and saved (encrypted).";
    case "CACHED_FOUND": return "Owner already saved. No new request was made.";
    case "NOT_FOUND": return "RentCast has no owner on record for this address. That answer is kept for 30 days so it is not requested again.";
    case "CACHED_NOT_FOUND": return "Already checked: no owner on record. No new request was made.";
    case "DISABLED": return "Owner lookup is switched off (RENTCAST_OWNER_LOOKUP_ENABLED). No request was made.";
    case "NOT_CONFIGURED": return "No RentCast API key is set. No request was made.";
    case "NO_ADDRESS": return "This room has no street address to look up. No request was made.";
    case "NOT_ALLOWED": return `The source rights do not allow this${reasons.length ? `: ${reasons.join("; ")}` : ""}. No request was made.`;
    case "BUDGET_EXHAUSTED": return "This month's RentCast allowance for the app is used up, so no request was made.";
    default: return "The lookup failed and nothing was saved. Please try again.";
  }
}

/** Look up the owner of this entry's room. Uses ONE request from the monthly allowance unless an answer is already
 *  stored for the room. Called the first time an admin opens the entry. */
export async function lookUpInterestOwner(key: string): Promise<OwnerLookupResult> {
  const raw = await request<Json>(`${interestPath(key)}/owner-lookup`, { method: "POST", body: JSON.stringify({ confirm: true }) });
  return {
    status: String(raw.status ?? "ERROR") as OwnerLookupStatus,
    requestMade: raw.request_made === true,
    reasons: Array.isArray(raw.reasons) ? (raw.reasons as unknown[]).map(String) : [],
    owner: toOwnerState(raw.owner),
    info: toLookupInfo(raw.owner_lookup),
  };
}

/** The email invitation that would go to the room's listing contact. Sends nothing. */
export async function previewInterestInvitation(key: string): Promise<InvitationPreview> {
  const raw = await request<Json>(`${interestPath(key)}/invitation-preview`);
  return {
    subject: String(raw.subject ?? ""),
    heading: String(raw.heading ?? ""),
    bodyLines: Array.isArray(raw.body_lines) ? (raw.body_lines as unknown[]).map(String) : [],
    ctaLabel: String(raw.cta_label ?? ""),
    templateVersion: String(raw.template_version ?? ""),
    canSend: raw.can_send === true,
    blockedReasons: Array.isArray(raw.blocked_reasons) ? (raw.blocked_reasons as unknown[]).map(String) : [],
    to: str(raw.to),
  };
}

export async function sendInterestInvitation(key: string): Promise<{ status: string; sentAt: string }> {
  const raw = await request<Json>(`${interestPath(key)}/invite`, { method: "POST", body: JSON.stringify({ confirm: true }) });
  return { status: String(raw.status ?? ""), sentAt: String(raw.sent_at ?? "") };
}

/** Correct the email the invitation goes to (nothing is sent). */
export async function editInterestProviderEmail(key: string, email: string): Promise<void> {
  await request<Json>(`${interestPath(key)}/provider-email`, { method: "PUT", body: JSON.stringify({ email }) });
}

export interface OwnerLetter {
  addressee: string[];
  salutation: string;
  heading: string;
  bodyLines: string[];
  linkLabel: string;
  linkUrl: string;
  optOutUrl: string;
  sender: string;
  templateVersion: string;
}

function toLetter(raw: Json): OwnerLetter {
  return {
    addressee: Array.isArray(raw.addressee) ? (raw.addressee as unknown[]).map(String) : [],
    salutation: String(raw.salutation ?? ""),
    heading: String(raw.heading ?? ""),
    bodyLines: Array.isArray(raw.body_lines) ? (raw.body_lines as unknown[]).map(String) : [],
    linkLabel: String(raw.link_label ?? ""),
    linkUrl: String(raw.link_url ?? ""),
    optOutUrl: String(raw.opt_out_url ?? ""),
    sender: String(raw.sender ?? ""),
    templateVersion: String(raw.template_version ?? ""),
  };
}

/** The letter that would be prepared for the owner. Records nothing. */
export async function previewOwnerLetter(key: string): Promise<{ canPrepare: boolean; blockedReasons: string[]; letter: OwnerLetter | null }> {
  const raw = await request<Json>(`${interestPath(key)}/owner-letter-preview`);
  return {
    canPrepare: raw.can_prepare === true,
    blockedReasons: Array.isArray(raw.blocked_reasons) ? (raw.blocked_reasons as unknown[]).map(String) : [],
    letter: raw.letter ? toLetter(raw.letter as Json) : null,
  };
}

/** Prepare the letter with the owner's own link and record it. Staff print and post it. */
export async function prepareOwnerLetter(key: string): Promise<{ letter: OwnerLetter; preparedAt: string }> {
  const raw = await request<Json>(`${interestPath(key)}/owner-letter`, { method: "POST", body: JSON.stringify({ confirm: true }) });
  return { letter: toLetter((raw.letter ?? {}) as Json), preparedAt: String(raw.prepared_at ?? "") };
}

export interface UnreachablePreview {
  subject: string;
  heading: string;
  bodyLines: string[];
  ctaLabel: string;
  ctaUrl: string;
  to: string | null;
  canSend: boolean;
  blockedReasons: string[];
}

/** The message the customer would get if nobody can be reached about this room. Sends nothing. */
export async function previewUnreachable(key: string): Promise<UnreachablePreview> {
  const raw = await request<Json>(`${interestPath(key)}/unreachable-preview`);
  return {
    subject: String(raw.subject ?? ""),
    heading: String(raw.heading ?? ""),
    bodyLines: Array.isArray(raw.body_lines) ? (raw.body_lines as unknown[]).map(String) : [],
    ctaLabel: String(raw.cta_label ?? ""),
    ctaUrl: String(raw.cta_url ?? ""),
    to: str(raw.to),
    canSend: raw.can_send === true,
    blockedReasons: Array.isArray(raw.blocked_reasons) ? (raw.blocked_reasons as unknown[]).map(String) : [],
  };
}

/** Mark the room "cannot be reached" and tell the customer. Only called after the admin has read the message. */
export async function markUnreachable(key: string): Promise<{ notifiedAt: string; to: string | null }> {
  const raw = await request<Json>(`${interestPath(key)}/unreachable`, { method: "POST", body: JSON.stringify({ confirm: true }) });
  return { notifiedAt: String(raw.notified_at ?? ""), to: str(raw.to) };
}

// -- the provider's side of the emailed link (no account) ----------------------------------------

export interface InvitationView {
  status: "ACTIVE" | "OPTED_OUT";
  area: string;
  roomType: string;
  rentText: string;
  senderEntity: string;
  privacyUrl: string;
  /** The provider said they would like to list the room. */
  responded?: boolean;
  /** A draft listing was started from this invitation. */
  claimed?: boolean;
}

function toView(raw: Json): InvitationView {
  return {
    status: raw.status === "OPTED_OUT" ? "OPTED_OUT" : "ACTIVE",
    area: String(raw.area ?? ""),
    roomType: String(raw.room_type ?? ""),
    rentText: String(raw.rent_text ?? ""),
    senderEntity: String(raw.sender_entity ?? ""),
    privacyUrl: String(raw.privacy_url ?? ""),
    responded: raw.responded === true,
    claimed: raw.claimed === true,
  };
}

export async function getInvitation(token: string): Promise<InvitationView> {
  return toView(await request<Json>(`/api/public/listing-invitations/view?token=${encodeURIComponent(token)}`));
}

/** The provider says "I would like to list this room". No account needed; the customers who were interested are told. */
export async function respondToInvitation(token: string): Promise<InvitationView> {
  return toView(
    await request<Json>("/api/public/listing-invitations/respond", { method: "POST", body: JSON.stringify({ token }) }),
  );
}

/** The provider, signed in, starts a DRAFT listing from the invitation. Nothing is published by this. */
export async function claimInvitedRoom(token: string): Promise<{ listingId: string; slug: string; state: string }> {
  const r = await request<Json>("/api/users/listing-invitations/claim", { method: "POST", body: JSON.stringify({ token }) });
  return { listingId: String(r.listing_id ?? ""), slug: String(r.slug ?? ""), state: String(r.state ?? "") };
}

export async function optOutOfInvitations(token: string): Promise<InvitationView> {
  return toView(
    await request<Json>("/api/public/listing-invitations/opt-out", { method: "POST", body: JSON.stringify({ token }) }),
  );
}
