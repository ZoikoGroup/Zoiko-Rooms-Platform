import { ApiError } from "@/lib/api-client";

/**
 * Public-website external room search (ZR-SEARCH-003). Anonymous, nothing is
 * stored for the visitor. A signed-in renter exchanges a card's sealed handle
 * for an opportunity they own, then uses the existing consent-gated contact
 * request (`requestProviderContact` in external-search.ts).
 */

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** The only markets the backend can search (never guess the visitor's country). */
export const EXTERNAL_MARKETS = [
  { code: "GB", label: "United Kingdom" },
  { code: "US", label: "United States" },
  { code: "AU", label: "Australia" },
  { code: "IN", label: "India" },
  { code: "NZ", label: "New Zealand" },
] as const;

/** ZR-SEARCH-003 Appendix D codes the backend returns in `message_code`. */
export type WebsiteMessageCode = "ZR-SRCH-001" | "ZR-SRCH-002" | "ZR-EXT-003" | null;

export interface WebsiteExternalCard {
  handle: string;
  /** Stable, opaque reference for the room: the same in every search, so the same room can be found again after
   *  the visitor signs in. It reveals nothing about the source. Null when the server gave none. */
  ref?: string | null;
  title: string;
  locationCity: string | null;
  locationRegion: string | null;
  locationCountry: string | null;
  rentMonthly: number | null;
  rentIsFrom: boolean;
  currency: string | null;
  roomType: string | null;
  availabilityText: string | null;
  lastSeenAt: string | null;
  /** "Last checked ..." or "Live"; a polled feed never says live. */
  freshness: string | null;
  /** Facts about the room. Never the owner, contact, address or source. */
  roomDetails: WebsiteRoomDetails | null;
}

export interface WebsiteRoomDetails {
  bedrooms: number | null;
  bathrooms: number | null;
  squareFeet: number | null;
  yearBuilt: number | null;
  daysOnMarket: number | null;
  /** ROOM | BED_SPACE | SHARED_ROOM | WHOLE_UNIT | UNKNOWN: what is actually being let. */
  scope: string | null;
  photos: string[];
  /** Approximate map position (about 1 km), never the exact address. */
  approxLatitude?: number | null;
  approxLongitude?: number | null;
}

function toRoomDetails(raw: unknown): WebsiteRoomDetails | null {
  if (!raw || typeof raw !== "object") return null;
  const d = raw as Record<string, unknown>;
  const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  return {
    bedrooms: num(d.bedrooms),
    bathrooms: num(d.bathrooms),
    squareFeet: num(d.square_feet),
    yearBuilt: num(d.year_built),
    daysOnMarket: num(d.days_on_market),
    scope: typeof d.inventory_scope === "string" ? d.inventory_scope : null,
    approxLatitude: num(d.approx_latitude),
    approxLongitude: num(d.approx_longitude),
    photos: Array.isArray(d.photos)
      ? d.photos.filter((u): u is string => typeof u === "string" && u.startsWith("https://")).slice(0, 6)
      : [],
  };
}

export interface WebsiteExternalSearch {
  state: string;
  messageCode: WebsiteMessageCode;
  disclosureText: string;
  cards: WebsiteExternalCard[];
  internalMatches: number;
}

type Json = Record<string, unknown>;

async function call<T>(path: string, init: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...init.headers },
    });
  } catch (err) {
    // A request the caller cancelled (the visitor kept typing) is not a disconnected server.
    if ((err as Error)?.name === "AbortError") throw err;
    throw new ApiError(0, "Server disconnected. Please make sure the backend is running and try again.");
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as Json;
    const detail = body.detail;
    throw new ApiError(res.status, typeof detail === "string" ? detail : `Request failed with ${res.status}`);
  }
  return res.json() as Promise<T>;
}

/** Search approved external sources for a city. Only meaningful after the
 *  visitor chose to (the page offers it when no Zoiko Rooms listing matches). */
export async function searchExternalRooms(
  city: string,
  country: string,
  signal?: AbortSignal,
): Promise<WebsiteExternalSearch> {
  const raw = await call<Json>("/api/public/rooms/search", {
    method: "POST",
    body: JSON.stringify({ city: city.trim(), country }),
    signal,
  });
  const matches = Array.isArray(raw.external_matches) ? (raw.external_matches as Json[]) : [];
  const handles = Array.isArray(raw.external_handles) ? (raw.external_handles as string[]) : [];
  const freshness = Array.isArray(raw.external_freshness) ? (raw.external_freshness as string[]) : [];
  const refs = Array.isArray(raw.external_refs) ? (raw.external_refs as string[]) : [];
  return {
    state: String(raw.state ?? ""),
    messageCode: (raw.message_code as WebsiteMessageCode) ?? null,
    disclosureText: String(raw.disclosure_text ?? ""),
    internalMatches: Number(raw.internal_matches ?? 0),
    // A card without its handle can't be acted on, so it is not shown.
    cards: matches.flatMap((m, i) =>
      handles[i]
        ? [
            {
              handle: handles[i],
              ref: refs[i] || null,
              title: String(m.title ?? "External listing"),
              locationCity: (m.location_city as string | null) ?? null,
              locationRegion: (m.location_region as string | null) ?? null,
              locationCountry: (m.location_country as string | null) ?? null,
              rentMonthly: (m.rent_monthly as number | null) ?? null,
              rentIsFrom: m.rent_is_from === true,
              currency: (m.currency as string | null) ?? null,
              roomType: (m.room_type as string | null) ?? null,
              availabilityText: (m.availability_text as string | null) ?? null,
              lastSeenAt: (m.last_seen_at as string | null) ?? null,
              freshness: freshness[i] ?? null,
              roomDetails: toRoomDetails(m.room_details),
            },
          ]
        : [],
    ),
  };
}

/** Turn a card the signed-in renter saw into an opportunity they own. Nothing is
 *  contacted. 401 = not signed in, 410 = the result expired (search again). */
export async function claimExternalCard(
  handle: string,
  signal?: AbortSignal,
): Promise<{ opportunityId: number }> {
  const raw = await call<Json>("/api/users/external-release/claim-card", {
    method: "POST",
    credentials: "include",
    body: JSON.stringify({ handle }),
    signal,
  });
  return { opportunityId: Number(raw.opportunity_id) };
}

// ---------------------------------------------------------------------------
// Interest before an account: the visitor leaves an email and phone, then creates an account, and the request
// carries on. Nothing is sent to the provider until they are signed in and have chosen what to share.
// ---------------------------------------------------------------------------

export interface InterestNotice {
  enabled: boolean;
  version: string;
  text: string;
}

/** The wording the form must show, and whether saving interest is switched on. Never throws: unknown = off. */
export async function getInterestNotice(signal?: AbortSignal): Promise<InterestNotice> {
  try {
    const raw = await call<Json>("/api/public/external-interest/notice", { method: "GET", signal });
    return { enabled: raw.enabled === true, version: String(raw.version ?? ""), text: String(raw.text ?? "") };
  } catch {
    return { enabled: false, version: "", text: "" };
  }
}

// The private secret the server hands back lives only in this browser. Presenting it after sign-up proves the
// same visitor who left the details is now signed in, so nobody can pick up an interest by typing an email.
const SECRET_KEY = "zr_interest_secrets";
const SECRET_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

interface StoredSecret {
  secret: string;
  savedAt: number;
}

export function readInterestSecrets(now = Date.now()): string[] {
  try {
    const list = JSON.parse(localStorage.getItem(SECRET_KEY) ?? "[]") as StoredSecret[];
    return list.filter((s) => s && typeof s.secret === "string" && now - s.savedAt <= SECRET_MAX_AGE_MS).map((s) => s.secret);
  } catch {
    return [];
  }
}

function addInterestSecret(secret: string): void {
  try {
    const kept = readInterestSecrets().slice(-9).map((s) => ({ secret: s, savedAt: Date.now() }));
    localStorage.setItem(SECRET_KEY, JSON.stringify([...kept, { secret, savedAt: Date.now() }]));
  } catch {
    /* private mode: the confirmed-email route still works */
  }
}

export function clearInterestSecrets(): void {
  try {
    localStorage.removeItem(SECRET_KEY);
  } catch {
    /* ignore */
  }
}

/** Save a signed-out visitor's interest in the room behind `handle`. The visitor must have seen the notice. */
export async function captureInterest(handle: string, email: string, phone: string, signal?: AbortSignal): Promise<void> {
  const raw = await call<Json>("/api/public/external-interest", {
    method: "POST",
    body: JSON.stringify({ handle, email: email.trim(), phone: phone.trim(), notice_accepted: true }),
    signal,
  });
  addInterestSecret(String(raw.secret ?? ""));
}

export interface ClaimedInterest {
  opportunityId: number;
  card: Pick<WebsiteExternalCard, "locationCity" | "locationRegion" | "locationCountry" | "roomType" | "rentMonthly" | "currency">;
}

/** Signed in: link this person's saved interests to their account. 401 = not signed in yet. `awaiting` is the
 *  number held back until the account's email is confirmed (a different browser than the one that saved them). */
export async function claimInterests(signal?: AbortSignal): Promise<{ claimed: ClaimedInterest[]; awaiting: number }> {
  const raw = await call<Json>("/api/users/external-interest/claim", {
    method: "POST",
    credentials: "include",
    body: JSON.stringify({ secrets: readInterestSecrets() }),
    signal,
  });
  const claimed = (Array.isArray(raw.claimed) ? (raw.claimed as Json[]) : []).map((c) => {
    const card = (c.card ?? {}) as Json;
    return {
      opportunityId: Number(c.opportunity_id),
      card: {
        locationCity: (card.location_city as string | null) ?? null,
        locationRegion: (card.location_region as string | null) ?? null,
        locationCountry: (card.location_country as string | null) ?? null,
        roomType: (card.room_type as string | null) ?? null,
        rentMonthly: (card.rent_monthly as number | null) ?? null,
        currency: (card.currency as string | null) ?? null,
      },
    };
  });
  if (claimed.length > 0 && Number(raw.awaiting_email_confirmation ?? 0) === 0) clearInterestSecrets();
  return { claimed, awaiting: Number(raw.awaiting_email_confirmation ?? 0) };
}

// Results are kept briefly so a visitor who signs in to continue comes back to them.
const STASH_KEY = "zr_external_results";
const STASH_MAX_AGE_MS = 25 * 60 * 1000; // shorter than the 30 min handle lifetime

export interface StashedSearch {
  city: string;
  country: string;
  result: WebsiteExternalSearch;
  savedAt: number;
}

export function stashSearch(city: string, country: string, result: WebsiteExternalSearch): void {
  try {
    const value: StashedSearch = { city, country, result, savedAt: Date.now() };
    sessionStorage.setItem(STASH_KEY, JSON.stringify(value));
  } catch {
    /* private mode: the visitor simply searches again */
  }
}

export function readStashedSearch(now = Date.now()): StashedSearch | null {
  try {
    const raw = sessionStorage.getItem(STASH_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw) as StashedSearch;
    return now - value.savedAt <= STASH_MAX_AGE_MS ? value : null;
  } catch {
    return null;
  }
}

export function clearStashedSearch(): void {
  try {
    sessionStorage.removeItem(STASH_KEY);
  } catch {
    /* ignore */
  }
}
