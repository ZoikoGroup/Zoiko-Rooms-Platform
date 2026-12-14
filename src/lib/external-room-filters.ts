import { convertAmount, humanizeRoomType, parsePriceFilter, rentPasses } from "@/lib/find-a-room-search";
import type { RoomCardData } from "@/components/user/ExternalRoomCard";

/**
 * The filters for the external (RentCast) rooms, separate from the Find a Room filters for Zoiko Rooms listings.
 *
 * Each kind of room gets only the filters it can honestly be checked against. A source such as RentCast gives the
 * rent, property type, bedrooms, bathrooms, size and how long the advert has been up; it does not say whether a
 * place is furnished, what amenities it has or when it is free. So those are not offered here at all, and nothing
 * is ever quietly ignored.
 *
 * This runs in the browser on the rooms the search already returned. It never asks a source for anything, so
 * changing a filter costs no request (a source's rooms are fetched once per city, whatever the filters).
 *
 * A room that does not state a value (no bedroom count, say) is left out when that filter is set, because we
 * cannot say it meets the limit.
 */
export interface ExternalFilterInput {
  /** "all", a whole number (most rent per month) or "above:N", in `priceCurrency`. */
  price: string;
  priceCurrency: string;
  /** Indicative exchange rates (USD per unit), as the Zoiko Rooms listings use. Null = same-currency only. */
  rates: Record<string, number> | null;
  /** "all" or a US state/region as the source gives it ("AK"). */
  state: string;
  /** "all" or a property type as the source names it, humanised ("Single family"). */
  propertyType: string;
  /** "all" or the fewest bedrooms ("2" = 2 or more). */
  bedrooms: string;
  /** "all" or the fewest bathrooms ("2" = 2 or more). */
  bathrooms: string;
  /** "all" or the smallest size in square feet. */
  minSize: string;
  /** "all" or the most days the advert may have been up. */
  listed: string;
  sortBy: "newest" | "plow" | "phigh" | "best";
}

export const NO_EXTERNAL_FILTERS: Omit<ExternalFilterInput, "priceCurrency" | "rates"> = {
  price: "all",
  state: "all",
  propertyType: "all",
  bedrooms: "all",
  bathrooms: "all",
  minSize: "all",
  listed: "all",
  // Newest first by default: the most recently listed rooms on top, then older ones day by day.
  sortBy: "newest",
};

export const BEDROOM_CHOICES = ["1", "2", "3", "4"] as const;
export const BATHROOM_CHOICES = ["1", "2", "3"] as const;
export const SIZE_CHOICES = [500, 750, 1000, 1500, 2000] as const;
export const LISTED_CHOICES = [7, 14, 30, 60] as const;

export interface ExternalFilterResult<T> {
  cards: T[];
  /** How many rooms there were before filtering. */
  total: number;
  /** Filters that were applied, in plain words ("2+ bedrooms"). */
  applied: string[];
  /** Rooms left out of a price limit only because no exchange rate was available to compare them. */
  hiddenByCurrency: number;
}

const norm = (s: string) => s.trim().toLowerCase();

/** A whole number from a filter value, or null for "all" or anything else. */
function count(value: string): number | null {
  return /^\d{1,6}$/.test(value.trim()) ? Number(value) : null;
}

/** Rent per month in the limit's currency, or null when it is unknown or cannot be converted. */
function rentIn(card: RoomCardData, currency: string, rates: Record<string, number> | null): number | null {
  if (card.rentMonthly == null) return null;
  return convertAmount(card.rentMonthly, card.currency ?? currency, currency, rates);
}

/** The states/regions present in these rooms (as the source gives them), for the State filter. A city name is not
 *  unique ("Palmer" is in Alaska, Massachusetts and Texas), so one search can return several. */
export function externalStates(cards: Pick<RoomCardData, "locationRegion">[]): string[] {
  const seen = new Map<string, string>();
  for (const c of cards) {
    const label = (c.locationRegion ?? "").trim();
    if (label && !seen.has(norm(label))) seen.set(norm(label), label);
  }
  return [...seen.values()].sort((a, b) => a.localeCompare(b));
}

/** The property types present in these rooms, as the source names them, for the type filter's choices. */
export function externalPropertyTypes(cards: Pick<RoomCardData, "roomType">[]): string[] {
  const seen = new Map<string, string>();
  for (const c of cards) {
    const label = humanizeRoomType(c.roomType);
    if (label && !seen.has(norm(label))) seen.set(norm(label), label);
  }
  return [...seen.values()].sort((a, b) => a.localeCompare(b));
}

export function filterExternalCards<T extends RoomCardData>(cards: T[], f: ExternalFilterInput): ExternalFilterResult<T> {
  const applied: string[] = [];
  let hiddenByCurrency = 0;
  let out = [...cards];

  const price = parsePriceFilter(f.price);
  if (price.kind !== "all") {
    applied.push(
      price.kind === "above"
        ? `Price above ${price.floor.toLocaleString()} ${f.priceCurrency}`
        : `Price up to ${price.limit.toLocaleString()} ${f.priceCurrency}`,
    );
    out = out.filter((c) => {
      const rent = rentIn(c, f.priceCurrency, f.rates);
      // A room with no stated rent, or none we can compare, is left out: we cannot say it is within the limit.
      if (rent === null) {
        if (c.rentMonthly != null) hiddenByCurrency += 1;
        return false;
      }
      return rentPasses(rent, price);
    });
  }

  if (f.state !== "all") {
    applied.push(`State: ${f.state}`);
    out = out.filter((c) => norm(c.locationRegion ?? "") === norm(f.state));
  }

  if (f.propertyType !== "all") {
    applied.push(`Type: ${f.propertyType}`);
    out = out.filter((c) => norm(humanizeRoomType(c.roomType)) === norm(f.propertyType));
  }

  const beds = count(f.bedrooms);
  if (beds !== null) {
    applied.push(`${beds}+ bedroom${beds === 1 ? "" : "s"}`);
    out = out.filter((c) => c.roomDetails?.bedrooms != null && c.roomDetails.bedrooms >= beds);
  }

  const baths = count(f.bathrooms);
  if (baths !== null) {
    applied.push(`${baths}+ bathroom${baths === 1 ? "" : "s"}`);
    out = out.filter((c) => c.roomDetails?.bathrooms != null && c.roomDetails.bathrooms >= baths);
  }

  const size = count(f.minSize);
  if (size !== null) {
    applied.push(`${size.toLocaleString()}+ sq ft`);
    out = out.filter((c) => c.roomDetails?.squareFeet != null && c.roomDetails.squareFeet >= size);
  }

  const days = count(f.listed);
  if (days !== null) {
    applied.push(`Listed within ${days} days`);
    out = out.filter((c) => c.roomDetails?.daysOnMarket != null && c.roomDetails.daysOnMarket <= days);
  }

  if (f.sortBy === "plow" || f.sortBy === "phigh") {
    const dir = f.sortBy === "plow" ? 1 : -1;
    out.sort((a, b) => {
      const ra = rentIn(a, f.priceCurrency, f.rates);
      const rb = rentIn(b, f.priceCurrency, f.rates);
      if (ra === null && rb === null) return 0;
      if (ra === null) return 1; // a room whose rent cannot be compared goes last in either direction
      if (rb === null) return -1;
      return (ra - rb) * dir;
    });
  } else if (f.sortBy === "newest") {
    out.sort((a, b) => {
      const da = a.roomDetails?.daysOnMarket ?? null;
      const db = b.roomDetails?.daysOnMarket ?? null;
      if (da === null && db === null) return 0;
      if (da === null) return 1; // an advert of unknown age goes last
      if (db === null) return -1;
      return da - db;
    });
  }

  return { cards: out, total: cards.length, applied, hiddenByCurrency };
}

/** True when the visitor has any filter set, or a sort other than the default (newest first). */
export function hasExternalFilters(f: ExternalFilterInput): boolean {
  return (
    f.price !== "all" || f.state !== "all" || f.propertyType !== "all" || f.bedrooms !== "all" || f.bathrooms !== "all" ||
    f.minSize !== "all" || f.listed !== "all" || f.sortBy !== "newest"
  );
}
