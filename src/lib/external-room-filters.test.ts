import { describe, it, expect } from "vitest";
import {
  NO_EXTERNAL_FILTERS, externalPropertyTypes, externalStates, filterExternalCards, hasExternalFilters, type ExternalFilterInput,
} from "@/lib/external-room-filters";
import type { RoomCardData } from "@/components/user/ExternalRoomCard";

const NONE: ExternalFilterInput = { ...NO_EXTERNAL_FILTERS, priceCurrency: "USD", rates: null };

type Details = NonNullable<RoomCardData["roomDetails"]>;
const details = (over: Partial<Details> = {}): Details => ({
  bedrooms: 1, bathrooms: 1, squareFeet: 700, yearBuilt: null, daysOnMarket: 10, scope: "WHOLE_UNIT", photos: [], ...over,
});

function room(id: string, rent: number | null, over: Partial<RoomCardData> = {}): RoomCardData & { id: string } {
  return {
    id, locationCity: "Dallas", locationRegion: "TX", locationCountry: "US", rentMonthly: rent, rentIsFrom: false,
    currency: "USD", roomType: "Apartment", availabilityText: null, freshness: null, roomDetails: details(), ...over,
  };
}

const ROOMS = [room("a", 2020), room("b", 953), room("c", 5064), room("d", 1418), room("e", 1476)];
const ids = (r: { cards: { id: string }[] }) => r.cards.map((c) => c.id);

describe("filterExternalCards", () => {
  it("with no filters returns every room, newest first by default, and says nothing", () => {
    const r = filterExternalCards(ROOMS, NONE);
    expect(ids(r)).toEqual(["a", "b", "c", "d", "e"]); // same age: the source's order is kept
    expect(NONE.sortBy).toBe("newest");
    expect(r).toMatchObject({ total: 5, applied: [], hiddenByCurrency: 0 });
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
    expect(ids(r)).toEqual(["b"]); // 100,000 INR = 1,200 USD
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

  it("the 'above' price option shows only the dearer rooms", () => {
    const r = filterExternalCards(ROOMS, { ...NONE, price: "above:2020" });
    expect(ids(r)).toEqual(["c"]); // 2,020 itself is not "above"
    expect(r.applied).toEqual(["Price above 2,020 USD"]);
  });

  it("matches a property type by the source's name, ignoring case and underscores", () => {
    const set = [room("apt", 1000), room("sf", 1000, { roomType: "SINGLE_FAMILY" }), room("none", 1000, { roomType: null })];
    expect(ids(filterExternalCards(set, { ...NONE, propertyType: "Apartment" }))).toEqual(["apt"]);
    expect(ids(filterExternalCards(set, { ...NONE, propertyType: "single family" }))).toEqual(["sf"]);
    expect(filterExternalCards(set, { ...NONE, propertyType: "Condo" }).cards).toEqual([]);
  });

  it("bedrooms and bathrooms mean 'at least', and a room that does not say is left out", () => {
    const set = [
      room("s", 1, { roomDetails: details({ bedrooms: 0, bathrooms: 1 }) }), // a studio
      room("two", 1, { roomDetails: details({ bedrooms: 2, bathrooms: 1.5 }) }),
      room("four", 1, { roomDetails: details({ bedrooms: 4, bathrooms: 3 }) }),
      room("blank", 1, { roomDetails: details({ bedrooms: null, bathrooms: null }) }),
      room("nodetails", 1, { roomDetails: null }),
    ];
    expect(ids(filterExternalCards(set, { ...NONE, bedrooms: "2" }))).toEqual(["two", "four"]);
    expect(ids(filterExternalCards(set, { ...NONE, bedrooms: "4" }))).toEqual(["four"]);
    expect(ids(filterExternalCards(set, { ...NONE, bathrooms: "2" }))).toEqual(["four"]); // 1.5 baths is under 2
    expect(filterExternalCards(set, { ...NONE, bedrooms: "2" }).applied).toEqual(["2+ bedrooms"]);
    expect(filterExternalCards(set, { ...NONE, bedrooms: "1" }).applied).toEqual(["1+ bedroom"]);
  });

  it("size is a minimum in square feet, and days listed is a maximum", () => {
    const set = [
      room("small", 1, { roomDetails: details({ squareFeet: 450, daysOnMarket: 3 }) }),
      room("big", 1, { roomDetails: details({ squareFeet: 1800, daysOnMarket: 45 }) }),
      room("unknown", 1, { roomDetails: details({ squareFeet: null, daysOnMarket: null }) }),
    ];
    expect(ids(filterExternalCards(set, { ...NONE, minSize: "1000" }))).toEqual(["big"]);
    expect(ids(filterExternalCards(set, { ...NONE, listed: "7" }))).toEqual(["small"]);
    expect(ids(filterExternalCards(set, { ...NONE, listed: "60" }))).toEqual(["small", "big"]);
    expect(filterExternalCards(set, { ...NONE, minSize: "1000", listed: "60" }).applied).toEqual(["1,000+ sq ft", "Listed within 60 days"]);
  });

  it("sorts by rent low-to-high or high-to-low, with an unknown rent always last", () => {
    const set = [...ROOMS, room("n", null)];
    expect(ids(filterExternalCards(set, { ...NONE, sortBy: "plow" }))).toEqual(["b", "d", "e", "a", "c", "n"]);
    expect(ids(filterExternalCards(set, { ...NONE, sortBy: "phigh" }))).toEqual(["c", "a", "e", "d", "b", "n"]);
  });

  it("by default lists the most recently listed rooms first and the older ones after, day by day", () => {
    const set = [45, 3, 88, 20, 3].map((d, i) => room(`r${i}`, 1, { roomDetails: details({ daysOnMarket: d }) }));
    expect(ids(filterExternalCards(set, NONE))).toEqual(["r1", "r4", "r3", "r0", "r2"]);
    expect(filterExternalCards(set, NONE).total).toBe(5); // nothing is hidden
  });

  it("sorts newest first by days listed, with an advert of unknown age last", () => {
    const set = [
      room("old", 1, { roomDetails: details({ daysOnMarket: 50 }) }),
      room("unknown", 1, { roomDetails: null }),
      room("new", 1, { roomDetails: details({ daysOnMarket: 2 }) }),
    ];
    expect(ids(filterExternalCards(set, { ...NONE, sortBy: "newest" }))).toEqual(["new", "old", "unknown"]);
  });

  it("combines filters, and does not change the rooms it was given", () => {
    const input = [...ROOMS];
    const r = filterExternalCards(input, { ...NONE, price: "2100", propertyType: "Apartment", bedrooms: "1", sortBy: "plow" });
    expect(ids(r)).toEqual(["b", "d", "e", "a"]);
    expect(r.applied).toEqual(["Price up to 2,100 USD", "Type: Apartment", "1+ bedroom"]);
    expect(input.map((c) => c.id)).toEqual(["a", "b", "c", "d", "e"]);
    expect(hasExternalFilters({ ...NONE, price: "2100" })).toBe(true);
    expect(hasExternalFilters({ ...NONE, sortBy: "plow" })).toBe(true);
    expect(hasExternalFilters({ ...NONE, sortBy: "newest" })).toBe(false); // the default sort is not a filter
  });
});

describe("externalPropertyTypes", () => {
  it("lists each type the source returned once, humanised and sorted", () => {
    const cards = [{ roomType: "Single Family" }, { roomType: "APARTMENT" }, { roomType: "single family" }, { roomType: null }];
    expect(externalPropertyTypes(cards)).toEqual(["APARTMENT", "Single Family"]);
  });
});

describe("the states in the rooms (a city name is not unique: Palmer is in AK, MA and TX)", () => {
  const set = [
    room("ak1", 1, { locationRegion: "AK" }), room("ma", 1, { locationRegion: "MA" }),
    room("ak2", 1, { locationRegion: "ak" }), room("tx", 1, { locationRegion: "TX" }), room("none", 1, { locationRegion: null }),
  ];

  it("the State filter keeps only rooms in the chosen state, ignoring case, and says so", () => {
    const r = filterExternalCards(set, { ...NONE, state: "AK" });
    expect(ids(r)).toEqual(["ak1", "ak2"]);
    expect(r.applied).toEqual(["State: AK"]);
    expect(hasExternalFilters({ ...NONE, state: "AK" })).toBe(true);
  });

  it("lists each state once, sorted, and none for a room that gives no state", () => {
    expect(externalStates(set)).toEqual(["AK", "MA", "TX"]);
    expect(externalStates([{ locationRegion: null }])).toEqual([]);
  });
});
