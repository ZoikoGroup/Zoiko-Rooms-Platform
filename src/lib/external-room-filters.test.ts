import { describe, it, expect } from "vitest";
import { filterExternalCards, hasExternalFilters, type ExternalFilterInput } from "@/lib/external-room-filters";
import type { RoomCardData } from "@/components/user/ExternalRoomCard";

const NONE: ExternalFilterInput = {
  price: "all", priceCurrency: "USD", rates: null, roomType: "all", furnished: "all", availability: "all",
  stayMonths: 0, bathrooms: [], amenities: [], accessibility: [], sortBy: "best",
};

function room(id: string, rent: number | null, over: Partial<RoomCardData> = {}): RoomCardData & { id: string } {
  return {
    id, locationCity: "Dallas", locationRegion: "TX", locationCountry: "US", rentMonthly: rent, rentIsFrom: false,
    currency: "USD", roomType: "Apartment", availabilityText: null, freshness: null,
    roomDetails: { bedrooms: 1, bathrooms: 1, squareFeet: 700, yearBuilt: null, daysOnMarket: 10, scope: "WHOLE_UNIT", photos: [] },
    ...over,
  };
}

const ROOMS = [room("a", 2020), room("b", 953), room("c", 5064), room("d", 1418), room("e", 1476)];
const ids = (r: { cards: { id: string }[] }) => r.cards.map((c) => c.id);

describe("filterExternalCards", () => {
  it("with no filters returns every room, in the order the source gave them, and says nothing", () => {
    const r = filterExternalCards(ROOMS, NONE);
    expect(ids(r)).toEqual(["a", "b", "c", "d", "e"]);
    expect(r).toMatchObject({ total: 5, applied: [], notApplied: [], hiddenByCurrency: 0 });
    expect(hasExternalFilters(NONE)).toBe(false);
  });

  it("a price limit keeps rooms at or under it, in the limit's currency", () => {
    const r = filterExternalCards(ROOMS, { ...NONE, price: "1476" });
    expect(ids(r)).toEqual(["b", "d", "e"]); // 1,476 itself is included
    expect(r.applied).toEqual(["Price up to 1,476 USD"]);
    expect(filterExternalCards(ROOMS, { ...NONE, price: "900" }).cards).toEqual([]);
  });

  it("compares a rupee limit with dollar rents at the indicative rate", () => {
    const rates = { USD: 1, INR: 0.012 }; // 1 INR = 0.012 USD
    const r = filterExternalCards(ROOMS, { ...NONE, price: "100000", priceCurrency: "INR", rates });
    // 100,000 INR = 1,200 USD; only the 953 room fits.
    expect(ids(r)).toEqual(["b"]);
  });

  it("leaves out, and counts, rooms it cannot compare because there is no exchange rate", () => {
    const mixed = [room("gbp", 700, { currency: "GBP" }), room("usd", 900)];
    const r = filterExternalCards(mixed, { ...NONE, price: "1000", rates: { USD: 1 } });
    expect(ids(r)).toEqual(["usd"]);
    expect(r.hiddenByCurrency).toBe(1);
  });

  it("a room with no stated rent is left out only when a price limit is set", () => {
    const withNone = [room("x", null), room("y", 800)];
    expect(ids(filterExternalCards(withNone, NONE))).toEqual(["x", "y"]);
    expect(ids(filterExternalCards(withNone, { ...NONE, price: "1000" }))).toEqual(["y"]);
  });

  it("matches a room type by the source's name or by what is being let", () => {
    const set = [
      room("apt", 1000, { roomType: "Apartment" }),
      room("sf", 1000, { roomType: "Single Family" }),
      room("pr", 1000, { roomType: "Apartment", roomDetails: { bedrooms: 1, bathrooms: 1, squareFeet: null, yearBuilt: null, daysOnMarket: null, scope: "ROOM", photos: [] } }),
    ];
    expect(ids(filterExternalCards(set, { ...NONE, roomType: "apartment" }))).toEqual(["apt", "pr"]);
    expect(ids(filterExternalCards(set, { ...NONE, roomType: "Single family" }))).toEqual(["sf"]);
    expect(ids(filterExternalCards(set, { ...NONE, roomType: "Private room" }))).toEqual(["pr"]);
    expect(ids(filterExternalCards(set, { ...NONE, roomType: "Whole unit" }))).toEqual(["apt", "sf"]);
    expect(filterExternalCards(set, { ...NONE, roomType: "Studio" }).cards).toEqual([]);
  });

  it("names the filters a source cannot answer and does not use them to remove rooms", () => {
    const r = filterExternalCards(ROOMS, {
      ...NONE, furnished: "yes", availability: "date", stayMonths: 6, bathrooms: ["Private"],
      amenities: ["Wi-Fi"], accessibility: ["Lift access"], sortBy: "soon",
    });
    expect(ids(r)).toEqual(["a", "b", "c", "d", "e"]);
    expect(r.applied).toEqual([]);
    expect(r.notApplied).toEqual([
      "Furnished", "Availability / move-in date", "Length of stay", "Bathroom (private or shared)", "Amenities",
      "Accessibility", "Sort by soonest available",
    ]);
  });

  it("sorts by rent low-to-high or high-to-low, with an unknown rent always last", () => {
    const set = [...ROOMS, room("n", null)];
    expect(ids(filterExternalCards(set, { ...NONE, sortBy: "plow" }))).toEqual(["b", "d", "e", "a", "c", "n"]);
    expect(ids(filterExternalCards(set, { ...NONE, sortBy: "phigh" }))).toEqual(["c", "a", "e", "d", "b", "n"]);
  });

  it("combines price, type and sort, and does not change the rooms it was given", () => {
    const input = [...ROOMS];
    const r = filterExternalCards(input, { ...NONE, price: "2100", roomType: "Apartment", sortBy: "plow" });
    expect(ids(r)).toEqual(["b", "d", "e", "a"]);
    expect(r.applied).toEqual(["Price up to 2,100 USD", "Room type: Apartment"]);
    expect(input.map((c) => c.id)).toEqual(["a", "b", "c", "d", "e"]);
    expect(hasExternalFilters({ ...NONE, price: "2100" })).toBe(true);
  });
});

describe("the last price option: above the highest step", () => {
  it("shows the dearer rooms, so no room is out of reach of the filter", () => {
    const r = filterExternalCards(ROOMS, { ...NONE, price: "above:2020" });
    expect(ids(r)).toEqual(["c"]); // only the 5,064 room is above 2,020 (2,020 itself is not "above")
    expect(r.applied).toEqual(["Price above 2,020 USD"]);
  });

  it("compares a rupee 'above' limit with dollar rents at the indicative rate", () => {
    const rates = { USD: 1, INR: 0.012 };
    const r = filterExternalCards(ROOMS, { ...NONE, price: "above:100000", priceCurrency: "INR", rates });
    // 100,000 INR = 1,200 USD: rooms dearer than that.
    expect(ids(r)).toEqual(["a", "c", "d", "e"]);
  });

  it("leaves out, and counts, rooms it cannot compare for lack of a rate", () => {
    const mixed = [room("gbp", 700, { currency: "GBP" }), room("usd", 900)];
    const r = filterExternalCards(mixed, { ...NONE, price: "above:500", rates: { USD: 1 } });
    expect(ids(r)).toEqual(["usd"]);
    expect(r.hiddenByCurrency).toBe(1);
  });
});
