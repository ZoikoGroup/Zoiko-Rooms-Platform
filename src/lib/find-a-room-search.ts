/** The Find a Room search: does a room match the location text and every filter the visitor set?
 *  Kept apart from the page so it can be tested on its own. */

/** The parts of a room the search looks at. */
export interface SearchableRoom {
  title: string;
  area: string;
  city: string;
  roomType: string;
  monthlyRent: number;
  currency: string;
  minStayMonths: number;
  availableDate: string;
  /** "offer" = a renter already has an offer on it. Optional so older callers keep working. */
  roomState?: "available" | "offer";
  /** "closed" = the host isn't taking applications. */
  applicationsState?: "open" | "closed";
  furnishedState: "yes" | "part" | "no" | "unknown";
  bathroomType: string;
  amenities: string[];
  accessibility: string[];
}

export interface SearchCriteria {
  /** The location text from the search box. */
  query: string;
  /** "all" or the highest monthly rent, as text. */
  price: string;
  /** The currency that rent limit is in. */
  priceCurrency: string;
  /** Indicative US dollars per unit of each currency, to compare rooms priced in another currency.
   *  Without a rate for a room's currency that room can't be compared with the limit and isn't shown. */
  rates?: Record<string, number> | null;
  roomType: string;
  furnished: string;
  availability: string;
  /** The move-in date (YYYY-MM-DD), used by the "By my move-in date" availability option. */
  moveIn: string;
  /** How long the visitor wants to stay; 0 = flexible. A room whose minimum stay is longer is not shown. */
  stayMonths: number;
  bathrooms: string[];
  amenities: string[];
  accessibility: string[];
}

/** A room type as people read it: a listing may store "private_room" or "Private room" -- show and compare
 *  both as "Private room" so the Room Type filter doesn't list (or miss) the same type twice. */
export function humanizeRoomType(raw: string | null | undefined): string {
  const text = (raw ?? "").replace(/_/g, " ").replace(/\s+/g, " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
}

export function roomMatchesSearch(room: SearchableRoom, c: SearchCriteria): boolean {
  // Location text: matches the area, the city or the title.
  const q = c.query.toLowerCase().trim();
  if (q && q !== "all") {
    const found =
      room.area.toLowerCase().includes(q) || room.city.toLowerCase().includes(q) || room.title.toLowerCase().includes(q);
    if (!found) return false;
  }

  // A rent limit is in one currency; a room priced in another is compared at the indicative rate,
  // or left out when there is no rate to compare with.
  const price = parsePriceFilter(c.price);
  if (price.kind !== "all") {
    const rent = convertAmount(room.monthlyRent, room.currency, c.priceCurrency, c.rates);
    if (rent === null || !rentPasses(rent, price)) return false;
  }

  if (c.roomType !== "all" && room.roomType.toLowerCase() !== c.roomType.toLowerCase()) return false;

  if (c.furnished !== "all" && room.furnishedState !== c.furnished) return false;

  // By move-in date: only rooms that are free by then AND can actually be moved into -- not one that already
  // has an offer on it or that isn't taking applications.
  if (c.availability === "date") {
    if (room.availableDate > c.moveIn) return false;
    if (room.roomState === "offer" || room.applicationsState === "closed") return false;
  }

  if (c.stayMonths > 0 && room.minStayMonths > c.stayMonths) return false;

  if (c.bathrooms.length > 0 && !c.bathrooms.includes(room.bathroomType)) return false;

  // Every chosen amenity must be offered.
  if (c.amenities.length > 0 && !c.amenities.every((wanted) => offersAmenity(room.amenities, wanted))) return false;

  // Every chosen accessibility feature must be offered.
  if (c.accessibility.length > 0 && !c.accessibility.every((wanted) => room.accessibility.includes(wanted))) return false;

  return true;
}

// ---------------------------------------------------------------------------
// What a listing's amenities and tags say about the room. Hosts pick amenities from
// lib/amenities.ts (or type their own), so the filters have to understand those words.
// ---------------------------------------------------------------------------

export type FurnishedState = "yes" | "part" | "no" | "unknown";

/** Furnished / part furnished / unfurnished, from the amenities the host ticked or typed.
 *  "unknown" only when the listing says nothing about furnishing. */
export function deriveFurnishedState(amenities: string[]): FurnishedState {
  const text = amenities.map((a) => a.toLowerCase());
  if (text.some((a) => /\bpart[\s-]*furnish/.test(a))) return "part";
  if (text.some((a) => /\bun[\s-]*furnish/.test(a))) return "no";
  if (text.some((a) => /\bfurnish/.test(a))) return "yes";
  return "unknown";
}

/** Words a host might use for what a filter calls something else. */
const AMENITY_ALIASES: Record<string, string[]> = {
  workspace: ["workspace", "work space", "study table", "study desk", "desk"],
  laundry: ["laundry", "washing machine", "washer"],
  kitchen: ["kitchen"],
  "wi-fi": ["wi-fi", "wifi", "wi fi", "internet"],
};

/** Does the room offer the amenity the visitor asked for? */
export function offersAmenity(offered: string[], wanted: string): boolean {
  const key = wanted.toLowerCase();
  const terms = AMENITY_ALIASES[key] ?? [key];
  return offered.some((o) => terms.some((t) => o.toLowerCase().includes(t)));
}

/** "Step-free entrance" / "Lift access" -- from the listing's tags, and from amenities such as
 *  "Lift / Elevator" or "Step-free Entrance" that hosts tick. */
export function deriveAccessibility(tags: string[], amenities: string[]): string[] {
  const all = [...tags, ...amenities].map((t) => t.toLowerCase());
  const out: string[] = [];
  if (all.some((t) => t.includes("step-free") || t.includes("step free") || t.includes("level access"))) out.push("Step-free entrance");
  if (all.some((t) => t.includes("lift") || t.includes("elevator"))) out.push("Lift access");
  return out;
}

// ---------------------------------------------------------------------------
// Price limits: offered in the currency the visitor is looking at.
// ---------------------------------------------------------------------------

/** The price filter's value: "all", a number ("up to"), or "above:N" (the last option, for rooms dearer than the
 *  highest step, so no room is ever out of reach of the filter). */
export type PriceFilter = { kind: "all" } | { kind: "upto"; limit: number } | { kind: "above"; floor: number };

export function parsePriceFilter(value: string | null | undefined): PriceFilter {
  const text = (value ?? "all").trim();
  const above = /^above:(\d{1,9})$/.exec(text);
  if (above && Number(above[1]) > 0) return { kind: "above", floor: Number(above[1]) };
  if (/^\d{1,9}$/.test(text) && Number(text) > 0) return { kind: "upto", limit: Number(text) };
  return { kind: "all" };
}

export function aboveValue(floor: number): string {
  return `above:${floor}`;
}

/** Whether a monthly rent (already in the filter's currency) passes the price filter. */
export function rentPasses(rent: number, price: PriceFilter): boolean {
  if (price.kind === "upto") return rent <= price.limit;
  if (price.kind === "above") return rent > price.floor;
  return true;
}

/** Sensible "up to" steps per month, by currency. They reach high enough for the dearest rooms a visitor may see: a US
 *  room (about $1,500 to $5,000 a month) converted into rupees is over a lakh, so the top steps must go well past it. */
const PRICE_STEPS: Record<string, number[]> = {
  INR: [20000, 25000, 30000, 50000, 100000, 150000, 200000, 300000, 500000],
  GBP: [300, 400, 500, 600, 800, 1000, 1500, 2000, 3000],
  USD: [500, 750, 1000, 1500, 2000, 3000, 5000],
  EUR: [500, 750, 1000, 1500, 2000, 3000, 5000],
  AED: [1500, 2500, 3500, 5000, 7500, 10000, 15000, 20000],
  AUD: [600, 900, 1200, 1800, 2500, 3500, 5000],
  CAD: [600, 900, 1200, 1800, 2500, 3500, 5000],
};
const FALLBACK_PRICE_STEPS = [500, 1000, 2000, 5000, 10000];
/** The same ladder in US dollars, used to build steps for a currency that has no table of its own. */
const USD_LADDER = [500, 750, 1000, 1500, 2000, 3000, 5000];

/** A round number near `value` (1, 1.5, 2, 2.5, 3, 5, 7.5 times a power of ten), so "Up to ¥76,531" reads "Up to ¥75,000". */
function niceNumber(value: number): number {
  if (!(value > 0)) return 0;
  const power = Math.pow(10, Math.floor(Math.log10(value)));
  const unit = value / power;
  const nice = [1, 1.5, 2, 2.5, 3, 5, 7.5, 10].reduce((best, n) => (Math.abs(n - unit) < Math.abs(best - unit) ? n : best), 10);
  return Math.round(nice * power);
}

/** The "up to" steps to offer in `currency`. A currency with its own table uses it; any other is built from the dollar
 *  ladder at the indicative rates (so a visitor in, say, Singapore or Japan gets steps that make sense in their own
 *  money, not a fixed list that tops out at 10,000 and hides every room). Without rates it falls back to a plain list. */
export function priceStepsFor(currency: string, usdPerUnit?: Record<string, number> | null): number[] {
  const known = PRICE_STEPS[currency.toUpperCase()];
  if (known) return known;
  const rate = usdPerUnit?.[currency.toUpperCase()];
  if (rate && rate > 0) {
    const steps = [...new Set(USD_LADDER.map((usd) => niceNumber(usd / rate)).filter((n) => n > 0))].sort((a, b) => a - b);
    if (steps.length > 0) return steps;
  }
  return FALLBACK_PRICE_STEPS;
}

/** The currency most of these rooms are priced in (ties go to the alphabetically first). */
export function dominantCurrency(rooms: { currency: string }[], fallback = "INR"): string {
  const counts = new Map<string, number>();
  for (const room of rooms) counts.set(room.currency, (counts.get(room.currency) ?? 0) + 1);
  let best = fallback;
  let bestCount = 0;
  for (const [currency, count] of [...counts.entries()].sort(([a], [b]) => a.localeCompare(b))) {
    if (count > bestCount) {
      best = currency;
      bestCount = count;
    }
  }
  return best;
}

/** `amount` in `from`, expressed in `to` at the indicative rates -- or null when either has no rate. */
export function convertAmount(
  amount: number,
  from: string,
  to: string,
  usdPerUnit?: Record<string, number> | null,
): number | null {
  if (from === to) return amount;
  const fromRate = usdPerUnit?.[from.toUpperCase()];
  const toRate = usdPerUnit?.[to.toUpperCase()];
  if (!fromRate || !toRate) return null;
  return (amount * fromRate) / toRate;
}

/** Compare two rooms' monthly rent for "Price, low to high" even when they are priced in different currencies:
 *  both are expressed in `currency` at the indicative rates. A room whose rent can't be converted goes last
 *  (comparing 24,000 rupees with 800 pounds as bare numbers would be meaningless). */
export function compareByRent(
  a: { monthlyRent: number; currency: string },
  b: { monthlyRent: number; currency: string },
  currency: string,
  usdPerUnit?: Record<string, number> | null,
  direction: "asc" | "desc" = "asc",
): number {
  const rentA = convertAmount(a.monthlyRent, a.currency, currency, usdPerUnit);
  const rentB = convertAmount(b.monthlyRent, b.currency, currency, usdPerUnit);
  if (rentA === null && rentB === null) return 0;
  if (rentA === null) return 1; // unconvertible rooms go last in either direction
  if (rentB === null) return -1;
  return direction === "asc" ? rentA - rentB : rentB - rentA;
}

/** The move-in date to search with: a date before today can't be moved into, so it counts as today. */
export function effectiveMoveIn(moveIn: string, today: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(moveIn) && moveIn >= today ? moveIn : today;
}

/** The day a room can be moved into: the host's date, or today when there is none or it has passed. */
export function availabilityDate(availableFrom: string | null | undefined, today: string): string {
  return availableFrom && /^\d{4}-\d{2}-\d{2}$/.test(availableFrom) && availableFrom > today ? availableFrom : today;
}
