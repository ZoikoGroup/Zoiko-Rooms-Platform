import { ApiError } from "@/lib/api-client";

/**
 * REST client for the ZR-AI-SEARCH-001 external search protocol (Phase 0).
 * Calls the thin /api/users/external-search/* and /api/admin/external-search/*
 * endpoints, which share the same deterministic orchestrator/outreach services
 * as the chat tools. Backend payloads are snake_case; this module maps them to
 * camelCase types for the UI.
 */

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type ExternalSearchState =
  | "INTERNAL_VERIFIED"
  | "INTERNAL_ZERO"
  | "EXTERNAL_FALLBACK_ELIGIBLE"
  | "EXTERNAL_QUEUED"
  | "EXTERNAL_DISCOVERED"
  | "NEEDS_PROVIDER_CONSENT"
  | "REQUIRES_UNLOCK"
  | "BLOCKED";

export interface ExternalSearchRequest {
  q?: string;
  city?: string;
  country?: string;
  minPrice?: number;
  maxPrice?: number;
}

// The source identity is never sent to the client (ZR-AI-SEARCH-001 §8).
/**
 * §7.4 minimal lead summary: the only renter details shareable before the
 * provider accepts. Must match LEAD_SUMMARY_FIELDS in the backend schema.
 */
export const LEAD_SUMMARY_FIELDS = [
  { key: "desired_area", label: "Desired area" },
  { key: "move_in_window", label: "Move-in date or window" },
  { key: "budget_band", label: "Budget band" },
  { key: "room_type", label: "Room type" },
  { key: "occupants", label: "Number of occupants" },
  { key: "requirements", label: "Objective requirements (e.g. furnished)" },
] as const;

export const DEFAULT_LEAD_SUMMARY: string[] = ["desired_area", "move_in_window", "budget_band", "room_type"];

export interface ExternalCard {
  canonicalId: string | null;
  title: string;
  locationCity: string | null;
  locationRegion: string | null;
  locationCountry: string | null;
  rentMonthly: number | null;
  /** True when rentMonthly is the lowest advertised rent ("starting at"). */
  rentIsFrom: boolean;
  currency: string | null;
  deposit: number | null;
  availabilityText: string | null;
  roomType: string | null;
  occupancy: string | null;
  amenities: string[];
  distanceKm: number | null;
  qualityScore: number;
  imagesPresent: boolean;
  lastSeenAt: string | null;
  verificationStatus: string;
  isUnlocked: boolean;
  opportunityId: number | null;
}

export interface InternalRoomSummary {
  id: string;
  name: string;
  city: string;
  roomType: string | null;
  propertyType: string | null;
  state: string;
  pricePerMonth: number;
  currency: string | null;
  country?: string | null;
  /** Shown as-is; a published (or paid) listing is never implied verified. */
  verificationStatus: "INTERNAL_VERIFIED" | "INTERNAL_UNVERIFIED";
}

export interface ExternalSearchResponse {
  state: ExternalSearchState;
  internalMatches: number;
  internalResults: InternalRoomSummary[];
  externalMatches: ExternalCard[];
  fallbackTriggered: boolean;
  consentRequired: boolean;
  disclosureText: string;
  guardrailNotes: string[];
  auditId: string | null;
}

export interface ExternalContactResult {
  outreachId: number;
  status: string;
  channel: string;
}

export interface MyExternalOpportunity {
  opportunityId: number;
  externalOpportunityId: string;
  status: string;
  verificationStatus: string;
  approxLocation: string | null;
  outreachStatus: string;
  providerResponse: string;
  requestedAt: string | null;
  masked: boolean;
}

export interface OutreachQueueItem {
  outreachId: number;
  opportunityId: number;
  externalOpportunityId: string;
  status: string;
  verificationStatus: string;
  approxLocation: string | null;
  channel: string;
  outreachStatus: string;
  requestedAt: string | null;
  requestedByUserId: number;
  requestedByEmail: string | null;
  sourceId: string;
  roomType: string | null;
  inventoryScope: string | null;
  priceMinor: number | null;
  currency: string | null;
  pricePeriod: string | null;
  providerName: string | null;
  contactAvailable: boolean;
}

export interface OutreachDetail extends OutreachQueueItem {
  exactAddress: string | null;
  sourceUrl: string | null;
  providerContact: string | null;
  providerResponse: string | null;
}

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
    throw new ApiError(res.status, (body.detail as string) ?? `Request to ${path} failed with ${res.status}`);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

function toExternalCard(raw: Json): ExternalCard {
  return {
    canonicalId: (raw.canonical_id as string | null) ?? null,
    title: String(raw.title ?? "[External listing]"),
    locationCity: (raw.location_city as string | null) ?? null,
    locationRegion: (raw.location_region as string | null) ?? null,
    locationCountry: (raw.location_country as string | null) ?? null,
    rentMonthly: (raw.rent_monthly as number | null) ?? null,
    rentIsFrom: raw.rent_is_from === true,
    currency: (raw.currency as string | null) ?? null,
    deposit: (raw.deposit as number | null) ?? null,
    availabilityText: (raw.availability_text as string | null) ?? null,
    roomType: (raw.room_type as string | null) ?? null,
    occupancy: (raw.occupancy as string | null) ?? null,
    amenities: Array.isArray(raw.amenities) ? (raw.amenities as string[]) : [],
    distanceKm: (raw.distance_km as number | null) ?? null,
    qualityScore: Number(raw.quality_score ?? 0),
    imagesPresent: Boolean(raw.images_present),
    lastSeenAt: (raw.last_seen_at as string | null) ?? null,
    verificationStatus: String(raw.verification_status ?? "NOT_VERIFIED_BY_ZOIKO_ROOMS"),
    isUnlocked: Boolean(raw.is_unlocked),
    opportunityId: raw.opportunity_id != null ? Number(raw.opportunity_id) : null,
  };
}

function toInternalRoomSummary(raw: Json): InternalRoomSummary {
  return {
    id: String(raw.id ?? ""),
    name: String(raw.name ?? ""),
    city: String(raw.city ?? ""),
    roomType: (raw.roomType as string | null) ?? null,
    propertyType: (raw.propertyType as string | null) ?? null,
    state: String(raw.state ?? ""),
    pricePerMonth: Number(raw.pricePerMonth ?? 0),
    currency: (raw.currency as string | null) ?? null,
    country: (raw.country as string | null) ?? undefined,
    verificationStatus:
      raw.verificationStatus === "INTERNAL_VERIFIED" ? "INTERNAL_VERIFIED" : "INTERNAL_UNVERIFIED",
  };
}

function toMyOpportunity(raw: Json): MyExternalOpportunity {
  return {
    opportunityId: Number(raw.opportunity_id ?? 0),
    externalOpportunityId: String(raw.external_opportunity_id ?? ""),
    status: String(raw.status ?? ""),
    verificationStatus: String(raw.verification_status ?? ""),
    approxLocation: (raw.approx_location as string | null) ?? null,
    outreachStatus: String(raw.outreach_status ?? ""),
    providerResponse: String(raw.provider_response ?? "NO_RESPONSE"),
    requestedAt: (raw.requested_at as string | null) ?? null,
    masked: Boolean(raw.masked),
  };
}

function toOutreachQueueItem(raw: Json): OutreachQueueItem {
  return {
    outreachId: Number(raw.outreach_id ?? 0),
    opportunityId: Number(raw.opportunity_id ?? 0),
    externalOpportunityId: String(raw.external_opportunity_id ?? ""),
    status: String(raw.status ?? ""),
    verificationStatus: String(raw.verification_status ?? ""),
    approxLocation: (raw.approx_location as string | null) ?? null,
    channel: String(raw.channel ?? ""),
    outreachStatus: String(raw.outreach_status ?? ""),
    requestedAt: (raw.requested_at as string | null) ?? null,
    requestedByUserId: Number(raw.requested_by_user_id ?? 0),
    requestedByEmail: (raw.requested_by_email as string | null) ?? null,
    sourceId: String(raw.source_id ?? ""),
    roomType: (raw.room_type as string | null) ?? null,
    inventoryScope: (raw.inventory_scope as string | null) ?? null,
    priceMinor: raw.advertised_price_minor == null ? null : Number(raw.advertised_price_minor),
    currency: (raw.advertised_price_currency as string | null) ?? null,
    pricePeriod: (raw.price_period as string | null) ?? null,
    providerName: (raw.provider_name as string | null) ?? null,
    contactAvailable: Boolean(raw.contact_available),
  };
}

/** Internal-first room search with a controlled external fallback. */
export async function searchRooms(
  requestBody: ExternalSearchRequest,
  signal?: AbortSignal
): Promise<ExternalSearchResponse> {
  const raw = await request<Json>("/api/users/external-search/search", {
    method: "POST",
    body: JSON.stringify(requestBody),
    signal,
  });
  return {
    state: String(raw.state ?? "BLOCKED") as ExternalSearchState,
    internalMatches: Number(raw.internal_matches ?? 0),
    internalResults: Array.isArray(raw.internal_results)
      ? raw.internal_results.map((r) => toInternalRoomSummary(r as Json))
      : [],
    externalMatches: Array.isArray(raw.external_matches)
      ? raw.external_matches.map((c) => toExternalCard(c as Json))
      : [],
    fallbackTriggered: Boolean(raw.fallback_triggered),
    consentRequired: Boolean(raw.consent_required),
    disclosureText: String(raw.disclosure_text ?? "External results are not verified by Zoiko Rooms."),
    guardrailNotes: Array.isArray(raw.guardrail_notes) ? (raw.guardrail_notes as string[]) : [],
    auditId: (raw.audit_id as string | null) ?? null,
  };
}

/** Ask Zoiko Rooms to contact the provider for an external opportunity. */
export async function requestProviderContact(
  opportunityId: number,
  payload: { message: string; consentFields: string[]; leadDetails?: Record<string, string> },
  signal?: AbortSignal
): Promise<ExternalContactResult> {
  const raw = await request<Json>(`/api/users/external-search/opportunities/${opportunityId}/contact`, {
    method: "POST",
    body: JSON.stringify({
      message: payload.message,
      consent_fields: payload.consentFields,
      lead_details: payload.leadDetails ?? {},
    }),
    signal,
  });
  return {
    outreachId: Number(raw.outreach_id ?? 0),
    status: String(raw.status ?? ""),
    channel: String(raw.channel ?? ""),
  };
}

/** List the current user's external discovery/contact requests (masked). */
export async function listMyExternalOpportunities(signal?: AbortSignal): Promise<MyExternalOpportunity[]> {
  const rows = await request<Json[]>("/api/users/external-search/opportunities", { signal });
  return rows.map((r) => toMyOpportunity(r as Json));
}

/** Admin: pending provider outreach queue. */
export async function listExternalOutreachQueue(limit = 50, signal?: AbortSignal): Promise<OutreachQueueItem[]> {
  const rows = await request<Json[]>(`/api/admin/external-search/outreach?limit=${limit}`, { signal });
  return rows.map((r) => toOutreachQueueItem(r as Json));
}
/** Admin: one request with the provider's contact (reading it is audited). */
export async function getExternalOutreachDetail(outreachId: number): Promise<OutreachDetail> {
  const raw = await request<Json>(`/api/admin/external-search/outreach/${outreachId}`);
  return {
    ...toOutreachQueueItem(raw),
    exactAddress: (raw.exact_address as string | null) ?? null,
    sourceUrl: (raw.source_url as string | null) ?? null,
    providerContact: (raw.provider_contact as string | null) ?? null,
    providerResponse: (raw.provider_response as string | null) ?? null,
  };
}

/** Admin: send the provider invitation now. `contactEmail` only when no contact is on file. */
export async function sendExternalOutreachInvitation(
  outreachId: number,
  contactEmail?: string
): Promise<{ outreachId: number; outreachStatus: string }> {
  const raw = await request<Json>(`/api/admin/external-search/outreach/${outreachId}/send`, {
    method: "POST",
    body: JSON.stringify(contactEmail ? { contact_email: contactEmail } : {}),
  });
  return { outreachId: Number(raw.outreach_id), outreachStatus: String(raw.outreach_status) };
}

// ---------------------------------------------------------------------------
// Provider journey (ZR-AI-SEARCH-001 Sections 9 and 11)
// ---------------------------------------------------------------------------

export interface ThreadMessage {
  id: number;
  from: "you" | "provider" | "renter";
  body: string;
  at: string | null;
}

export interface ReleaseState {
  available: boolean;
  youConsented: boolean;
  otherConsented: boolean;
  released: boolean;
  contact: string | null;
}

export interface ProviderRequestView {
  approxLocation: string | null;
  renterDemand: Record<string, string>;
  renterMessage: string;
  status: "AWAITING_RESPONSE" | "ACCEPTED" | "DECLINED" | string;
  acceptanceModel: string | null;
  options: Array<"CLAIM_AND_LIST" | "ONE_OFF_INTRODUCTION">;
  termsVersion: string | null;
  leadProtectionDays: number | null;
  senderEntity: string;
  messages: ThreadMessage[];
  canMessage: boolean;
  release: ReleaseState;
}

export interface RenterRequestView {
  outreachId: number;
  opportunityId: number;
  externalOpportunityId: string;
  approxLocation: string | null;
  verificationStatus: string;
  outreachStatus: string;
  providerResponse: string;
  providerName: string | null;
  requestedAt: string | null;
  canMessage: boolean;
  messages: ThreadMessage[];
  release: ReleaseState;
}

function toThread(raw: unknown): ThreadMessage[] {
  return Array.isArray(raw)
    ? raw.map((m) => {
        const r = m as Json;
        return {
          id: Number(r.id ?? 0),
          from: (r.from as ThreadMessage["from"]) ?? "renter",
          body: String(r.body ?? ""),
          at: (r.at as string | null) ?? null,
        };
      })
    : [];
}

function toRelease(raw: unknown): ReleaseState {
  const r = (raw ?? {}) as Json;
  return {
    available: Boolean(r.available),
    youConsented: Boolean(r.you_consented),
    otherConsented: Boolean(r.other_consented),
    released: Boolean(r.released),
    contact: (r.contact as string | null) ?? null,
  };
}

function toProviderView(r: Json): ProviderRequestView {
  return {
    approxLocation: (r.approx_location as string | null) ?? null,
    renterDemand: (r.renter_demand as Record<string, string>) ?? {},
    renterMessage: String(r.renter_message ?? ""),
    status: String(r.status ?? "AWAITING_RESPONSE"),
    acceptanceModel: (r.acceptance_model as string | null) ?? null,
    options: (Array.isArray(r.options) ? r.options : ["CLAIM_AND_LIST"]) as ProviderRequestView["options"],
    termsVersion: (r.terms_version as string | null) ?? null,
    leadProtectionDays: (r.lead_protection_days as number | null) ?? null,
    senderEntity: String(r.sender_entity ?? "Zoiko Realty Group Inc."),
    messages: toThread(r.messages),
    canMessage: Boolean(r.can_message),
    release: toRelease(r.release),
  };
}

function toRenterView(r: Json): RenterRequestView {
  return {
    outreachId: Number(r.outreach_id ?? 0),
    opportunityId: Number(r.opportunity_id ?? 0),
    externalOpportunityId: String(r.external_opportunity_id ?? ""),
    approxLocation: (r.approx_location as string | null) ?? null,
    verificationStatus: String(r.verification_status ?? "NOT_VERIFIED_BY_ZOIKO_ROOMS"),
    outreachStatus: String(r.outreach_status ?? ""),
    providerResponse: String(r.provider_response ?? "AWAITING_RESPONSE"),
    providerName: (r.provider_name as string | null) ?? null,
    requestedAt: (r.requested_at as string | null) ?? null,
    canMessage: Boolean(r.can_message),
    messages: toThread(r.messages),
    release: toRelease(r.release),
  };
}

const PORTAL = "/api/public/provider";

/**
 * Open the emailed link. It works once: the server swaps it for a session token that every other call below uses.
 * The token is kept for this browser tab only (sessionStorage), so a reload keeps working but a forwarded copy of
 * the email link, opened elsewhere, gets nothing. The emailed link itself still works for opting out.
 */
export async function openProviderSession(inviteToken: string): Promise<string> {
  const key = `zr-provider-session:${inviteToken.slice(-24)}`;
  try {
    const saved = window.sessionStorage.getItem(key);
    if (saved) return saved;
  } catch {
    /* storage can be blocked; fall through to a fresh exchange */
  }
  const r = await request<Json>(`${PORTAL}/exchange`, { method: "POST", body: JSON.stringify({ token: inviteToken }) });
  const session = String(r.session_token);
  try {
    window.sessionStorage.setItem(key, session);
  } catch {
    /* the session still works for this page load */
  }
  return session;
}

/** Provider (no account): the request behind their signed link. */
export async function getProviderRequest(token: string): Promise<ProviderRequestView> {
  return toProviderView(await request<Json>(`${PORTAL}/request`, { method: "POST", body: JSON.stringify({ token }) }));
}

export async function respondAsProvider(
  token: string,
  payload: { decision: "ACCEPT" | "DECLINE"; model?: string; providerName?: string; acceptedTerms?: boolean }
): Promise<ProviderRequestView> {
  return toProviderView(
    await request<Json>(`${PORTAL}/respond`, {
      method: "POST",
      body: JSON.stringify({
        token,
        decision: payload.decision,
        model: payload.model ?? null,
        provider_name: payload.providerName ?? null,
        accepted_terms: Boolean(payload.acceptedTerms),
      }),
    })
  );
}

export async function providerOptOut(token: string): Promise<void> {
  await request<Json>(`${PORTAL}/opt-out`, { method: "POST", body: JSON.stringify({ token }) });
}

export async function providerSendMessage(token: string, body: string): Promise<ProviderRequestView> {
  return toProviderView(await request<Json>(`${PORTAL}/messages`, { method: "POST", body: JSON.stringify({ token, body }) }));
}

export async function providerConsentToRelease(token: string): Promise<ProviderRequestView> {
  return toProviderView(await request<Json>(`${PORTAL}/release`, { method: "POST", body: JSON.stringify({ token }) }));
}

/** Renter: their contact requests, threads and contact-release state. */
export async function listMyRoomRequests(signal?: AbortSignal): Promise<RenterRequestView[]> {
  const rows = await request<Json[]>("/api/users/external-search/requests", { signal });
  return rows.map((r) => toRenterView(r as Json));
}

export async function sendRoomRequestMessage(outreachId: number, body: string): Promise<RenterRequestView> {
  return toRenterView(
    await request<Json>(`/api/users/external-search/requests/${outreachId}/messages`, {
      method: "POST",
      body: JSON.stringify({ body }),
    })
  );
}

export async function consentToShareContact(outreachId: number): Promise<RenterRequestView> {
  return toRenterView(await request<Json>(`/api/users/external-search/requests/${outreachId}/release`, { method: "POST" }));
}

export type ReportReason = "STALE" | "INACCURATE" | "SUSPICIOUS" | "OTHER";

export async function reportExternalOpportunity(opportunityId: number, reason: ReportReason, note = ""): Promise<void> {
  await request<Json>(`/api/users/external-search/opportunities/${opportunityId}/report`, {
    method: "POST",
    body: JSON.stringify({ reason, note }),
  });
}

/** Provider (signed in): claim the room from their link -> DRAFT listing. */
export async function claimExternalRoom(token: string): Promise<{ listingId: string; slug: string; state: string }> {
  const r = await request<Json>("/api/users/external-search/claim", { method: "POST", body: JSON.stringify({ token }) });
  return { listingId: String(r.listing_id ?? ""), slug: String(r.slug ?? ""), state: String(r.state ?? "") };
}

/** Host: reconfirm a published listing is still available (search freshness). */
export async function confirmListingAvailability(listingId: string): Promise<string | null> {
  const r = await request<Json>(`/api/users/external-search/listings/${encodeURIComponent(listingId)}/confirm-availability`, {
    method: "POST",
  });
  return (r.availability_confirmed_at as string | null) ?? null;
}
