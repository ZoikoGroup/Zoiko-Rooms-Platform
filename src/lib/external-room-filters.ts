import { convertAmount, humanizeRoomType, parsePriceFilter, rentPasses } from "@/lib/find-a-room-search";
import type { RoomCardData } from "@/components/user/ExternalRoomCard";

/**
 * The Find a Room filters, applied to the external rooms already on screen.
 *
 * This runs in the browser on the rooms the search returned. It never asks a source for anything, so changing a
 * filter costs no request at all (a source's rooms are fetched once per city, whatever the filters).
 *
 * Only filters an external room can honestly be checked against are applied. A source such as RentCast gives the
 * rent, bedrooms, bathrooms, size and type; it does not say whether a room is furnished, what amenities it has,
 * when it is free, or whether a bathroom is private. Those filters are NOT applied, and `notApplied` names them so
 * the page can say so instead of quietly ignoring them.
 */
export interface ExternalFilterInput {
  /** "all" or a whole number: the most rent per month, in `priceCurrency`. */
  price: string;
  priceCurrency: string;
  /** Indicative exchange rates (USD per unit), as the Zoiko Rooms listings use. Null = same-currency only. */
  rates: Record<string, number> | null;
  /** "all" or a room type chosen on the page. */
  roomType: string;
  furnished: string;
  availability: string;
  stayMonths: number;
  bathrooms: string[];
  amenities: string[];
  accessibility: string[];
  sortBy: "best" | "plow" | "phigh" | "soon";
}

export interface ExternalFilterResult<T> {
  cards: T[];
  /** How many rooms there were before filtering. */
  total: number;
  /** Filters that were applied, in plain words ("Price up to $1,500"). */
  applied: string[];
  /** Filters the visitor chose that the source cannot answer, so they were not applied. */
  notApplied: string[];
  /** Rooms left out of a price limit only because no exchange rate was available to compare them. */
  hiddenByCurrency: number;
}

const SCOPE_LABEL: Record<string, string> = {
  WHOLE_UNIT: "Whole unit",
  ROOM: "Private room",
  SHARED_ROOM: "Shared room",
  BED_SPACE: "Bed space",
};

const norm = (s: string) => s.trim().toLowerCase();

/** A room matches a chosen type by what the source calls it ("Apartment") or by what is being let ("Whole unit"). */
function typeMatches(card: RoomCardData, wanted: string): boolean {
  const w = norm(wanted);
  if (norm(humanizeRoomType(card.roomType)) === w) return true;
  const scope = card.roomDetails?.scope;
  return Boolean(scope && SCOPE_LABEL[scope] && norm(SCOPE_LABEL[scope]) === w);
}

/** Rent per month in the limit's currency, or null when it is unknown or cannot be converted. */
function rentIn(card: RoomCardData, currency: string, rates: Record<string, number> | null): number | null {
  if (card.rentMonthly == null) return null;
  return convertAmount(card.rentMonthly, card.currency ?? currency, currency, rates);
}

export function filterExternalCards<T extends RoomCardData>(cards: T[], f: ExternalFilterInput): ExternalFilterResult<T> {
  const applied: string[] = [];
  const notApplied: string[] = [];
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

  if (f.roomType !== "all") {
    applied.push(`Room type: ${f.roomType}`);
    out = out.filter((c) => typeMatches(c, f.roomType));
  }

  // Chosen filters the source cannot answer. Named, never silently dropped.
  if (f.furnished !== "all") notApplied.push("Furnished");
  if (f.availability !== "all") notApplied.push("Availability / move-in date");
  if (f.stayMonths > 0) notApplied.push("Length of stay");
  if (f.bathrooms.length > 0) notApplied.push("Bathroom (private or shared)");
  if (f.amenities.length > 0) notApplied.push("Amenities");
  if (f.accessibility.length > 0) notApplied.push("Accessibility");
  if (f.sortBy === "soon") notApplied.push("Sort by soonest available");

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
  }

  return { cards: out, total: cards.length, applied, notApplied, hiddenByCurrency };
}

/** True when the visitor has any filter set that this module looks at. */
export function hasExternalFilters(f: ExternalFilterInput): boolean {
  return f.price !== "all" || f.roomType !== "all" || f.sortBy === "plow" || f.sortBy === "phigh";
}
