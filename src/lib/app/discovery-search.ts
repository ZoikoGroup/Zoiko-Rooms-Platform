/**
 * App-view room discovery (Home, Search results, Room details): the small pure pieces.
 * The search itself is the website's Find a Room search (lib/find-a-room-search.ts and
 * lib/find-a-room-filters.ts), so the app and the website always show the same rooms.
 */

import {
  applyFiltersToParams,
  defaultFilters,
  STAY_VALUES,
  validStayMonths,
  type RoomFilters,
} from "@/lib/find-a-room-filters";
import { compareByRent, effectiveMoveIn, roomMatchesSearch, type SearchableRoom } from "@/lib/find-a-room-search";

const STAY_HINTS: Record<number, string> = {
  0: "Any stay of 30 nights or more",
  2: "A short stay",
  3: "About a season",
  6: "Half a year",
  9: "An academic year",
  12: "A full year",
  18: "A year and a half",
  24: "Two years or longer",
};

/** "1+ month" is the website's "Flexible" (no limit beyond the 30-night minimum). */
export const STAY_OPTIONS: { value: number; label: string; hint: string }[] = STAY_VALUES.map((v) => ({
  value: v,
  label: v === 0 ? "1+ month" : `${v} months`,
  hint: STAY_HINTS[v] ?? "",
}));

/** "1+ month", "6 months", or a typed-in "1 month" / "7 months". */
export function stayLabel(months: number): string {
  const m = validStayMonths(months);
  if (!m) return "1+ month";
  return m === 1 ? "1 month" : `${m} months`;
}

/** "1 Jun 2025", as the design writes dates. Empty for anything that isn't YYYY-MM-DD. */
export function shortDate(iso: string | null | undefined): string {
  if (!iso || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return "";
  const d = new Date(`${iso.slice(0, 10)}T12:00:00`);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

/**
 * The Search results address for Home's search card: the same ?city=&move=&stay= the
 * website's Find a Room page reads, so a search started in the app also works there.
 */
export function homeSearchHref(
  base: string,
  input: { place: string; moveIn: string; stayMonths: number },
  today: string,
): string {
  const filters: RoomFilters = {
    ...defaultFilters(today),
    city: input.place.trim().slice(0, 120),
    moveIn: /^\d{4}-\d{2}-\d{2}$/.test(input.moveIn) ? input.moveIn : today,
    stayMonths: validStayMonths(input.stayMonths),
  };
  const qs = applyFiltersToParams(new URLSearchParams(), filters, today).toString();
  return qs ? `${base}?${qs}` : base;
}

/** The parts of a room the app's results list sorts and filters on. */
export interface DiscoveryRoom extends SearchableRoom {
  id: string;
  freshnessScore: number;
}

/**
 * Rooms that match the filters, in the website's order: "best" puts rooms that can be
 * moved into closest to the chosen date first, and rooms that don't fit the stay or are
 * closed to applications last (the personalised boost on the website is not used here).
 */
export function searchRooms<T extends DiscoveryRoom>(
  rooms: T[],
  filters: RoomFilters,
  opts: { priceCurrency: string; rates: Record<string, number> | null; today: string },
): T[] {
  const moveIn = effectiveMoveIn(filters.moveIn, opts.today);
  const criteria = {
    query: filters.city,
    price: filters.price,
    priceCurrency: opts.priceCurrency,
    rates: opts.rates,
    roomType: filters.roomType,
    furnished: filters.furnished,
    availability: filters.availability,
    moveIn,
    stayMonths: filters.stayMonths,
    bathrooms: filters.bathrooms,
    amenities: filters.amenities,
    accessibility: filters.accessibility,
  };
  const moveInTime = new Date(moveIn).getTime();
  const score = (r: T) =>
    Math.abs(new Date(r.availableDate).getTime() - moveInTime) +
    (filters.stayMonths && r.minStayMonths > filters.stayMonths ? 9e9 : 0) +
    (r.applicationsState === "closed" ? 2e10 : 0) +
    r.freshnessScore * 1e7;
  return rooms
    .filter((r) => roomMatchesSearch(r, criteria))
    .sort((a, b) => {
      if (filters.sortBy === "plow") return compareByRent(a, b, opts.priceCurrency, opts.rates);
      if (filters.sortBy === "phigh") return compareByRent(a, b, opts.priceCurrency, opts.rates, "desc");
      if (filters.sortBy === "soon") return a.availableDate.localeCompare(b.availableDate) || compareByRent(a, b, opts.priceCurrency, opts.rates);
      return score(a) - score(b);
    });
}

/** How many of the "Filters" sheet's choices differ from the default (for the pill's badge). */
export function activeFilterCount(f: RoomFilters): number {
  return (
    (f.furnished !== "all" ? 1 : 0) +
    (f.availability !== "all" ? 1 : 0) +
    (f.sortBy !== "best" ? 1 : 0) +
    f.bathrooms.length +
    f.amenities.length +
    f.accessibility.length
  );
}

export type RoomFactKey = "type" | "tenants" | "bathroom" | "furnished" | "wifi" | "bills";

/**
 * The facts row on Room details ("Private room · 1 tenant · Shared bathroom · Furnished ·
 * Wi-Fi · Bills considered"): only facts the listing actually states.
 */
export function roomFacts(room: {
  roomType: string;
  guests?: number | null;
  bathroomType: "Private" | "Shared";
  hasEnsuite?: boolean | null;
  furnishedState: "yes" | "part" | "no" | "unknown";
  amenities: string[];
}): { key: RoomFactKey; label: string }[] {
  const facts: { key: RoomFactKey; label: string }[] = [];
  if (room.roomType) facts.push({ key: "type", label: room.roomType });
  if (room.guests && room.guests > 0) facts.push({ key: "tenants", label: room.guests === 1 ? "1 tenant" : `${room.guests} tenants` });
  facts.push({ key: "bathroom", label: room.bathroomType === "Private" ? "Private bathroom" : "Shared bathroom" });
  if (room.furnishedState === "yes") facts.push({ key: "furnished", label: "Furnished" });
  else if (room.furnishedState === "part") facts.push({ key: "furnished", label: "Part furnished" });
  else if (room.furnishedState === "no") facts.push({ key: "furnished", label: "Unfurnished" });
  const text = room.amenities.map((a) => a.toLowerCase());
  if (text.some((a) => /wi-?fi|wireless|internet|broadband/.test(a))) facts.push({ key: "wifi", label: "Wi-Fi" });
  // Bills: the host's own words ("Bills included", "Bills extra"), never a guess.
  const bills = room.amenities.find((a) => /bill/i.test(a));
  if (bills) facts.push({ key: "bills", label: bills.trim() });
  return facts;
}
