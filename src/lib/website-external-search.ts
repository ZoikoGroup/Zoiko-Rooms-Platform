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
] as const;

/** ZR-SEARCH-003 Appendix D codes the backend returns in `message_code`. */
export type WebsiteMessageCode = "ZR-SRCH-001" | "ZR-SRCH-002" | "ZR-EXT-003" | null;

export interface WebsiteExternalCard {
  handle: string;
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
