"use client";

/**
 * Data for the app-view discovery screens. Same sources as the website's Find a Room
 * (RentBrowser): every public room, minus the signed-in person's own listings, mapped the
 * same way, plus the indicative exchange rates and the visitor's currency.
 */

import { mapListingToFindARoomItem, type FindARoomItem } from "@/components/user/RentBrowser";
import { ApiError, apiClientFetch } from "@/lib/api-client";
import { listingsWithOpenApplication } from "@/lib/applications";
import {
  getExchangeRates,
  getVisitorCurrency,
  listAllPublicListings,
  listHostedListings,
  listRentalApplications,
  listSavedListingIds,
} from "@/lib/user-api";

export interface DiscoveryData {
  rooms: FindARoomItem[];
  /** Listing ids with an open application from this person. */
  appliedIds: Set<string>;
  rates: Record<string, number> | null;
  visitorCurrency: string | null;
}

export async function loadDiscoveryData(signedIn: boolean): Promise<DiscoveryData> {
  const region = typeof navigator !== "undefined" ? (navigator.language.split("-")[1] ?? "").slice(0, 2) : "";
  const tz = typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone : "";
  const [page, hosted, applications, rates, currency] = await Promise.all([
    listAllPublicListings(),
    signedIn ? listHostedListings().catch(() => []) : Promise.resolve([]),
    signedIn ? listRentalApplications().catch(() => []) : Promise.resolve([]),
    getExchangeRates().catch(() => null),
    getVisitorCurrency(region, tz).catch(() => null),
  ]);
  // A host only sees other people's rooms here; their own are under Listings.
  const own = new Set(hosted.map((h) => String(h.id)));
  const rooms = page.items.filter((item) => !own.has(String(item.id))).map((item, idx) => mapListingToFindARoomItem(item, idx));
  return {
    rooms,
    appliedIds: listingsWithOpenApplication(applications),
    rates: rates?.usdPerUnit ?? null,
    visitorCurrency: currency?.currency ?? null,
  };
}

/** Saved room ids, or null when nobody is signed in (hearts then lead to sign-in). */
export async function loadSavedIds(): Promise<Set<string> | null> {
  try {
    return new Set(await listSavedListingIds());
  } catch (err) {
    if (err instanceof ApiError && (err.status === 401 || err.status === 403)) return null;
    return new Set();
  }
}

// ------------------------------------------------------------------ Room Passport

export type PassportCheckKey = "identity" | "property" | "authority";
export type PassportEvidenceKey = "provider_declared" | "address_checked" | "document_reviewed";

export interface RoomPassportData {
  listingId: string;
  checks: { key: PassportCheckKey; verified: boolean; verifiedAt: string | null }[];
  evidence: { key: PassportEvidenceKey; at: string | null; detail: string }[];
}

/** Public Room Passport (backend services/public_room_passport.py): check dates and evidence kinds only. */
export function getRoomPassport(listingId: string): Promise<RoomPassportData> {
  return apiClientFetch<RoomPassportData>(`/api/public/listings/${encodeURIComponent(listingId)}/passport`);
}
