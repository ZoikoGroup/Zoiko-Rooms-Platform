import { describe, expect, it } from "vitest";
import { defaultFilters, filtersFromParams } from "@/lib/find-a-room-filters";
import { activeFilterCount, homeSearchHref, roomFacts, searchRooms, shortDate, stayLabel, type DiscoveryRoom } from "@/lib/app/discovery-search";

const TODAY = "2026-12-04";

function room(over: Partial<DiscoveryRoom> & { id: string }): DiscoveryRoom {
  return {
    title: "Bright room",
    area: "Shoreditch, London",
    city: "London",
    roomType: "Private room",
    monthlyRent: 950,
    currency: "GBP",
    minStayMonths: 3,
    availableDate: TODAY,
    roomState: "available",
    applicationsState: "open",
    furnishedState: "yes",
    bathroomType: "Shared",
    amenities: [],
    accessibility: [],
    freshnessScore: 0,
    ...over,
  };
}

describe("homeSearchHref", () => {
  it("writes the same address the website's Find a Room reads", () => {
    const href = homeSearchHref("/account/rent", { place: " London ", moveIn: "2027-01-10", stayMonths: 6 }, TODAY);
    expect(href).toBe("/account/rent?city=London&move=2027-01-10&stay=6");
    const back = filtersFromParams(new URL(href, "https://x").searchParams, TODAY);
    expect(back.city).toBe("London");
    expect(back.moveIn).toBe("2027-01-10");
    expect(back.stayMonths).toBe(6);
  });

  it("leaves defaults out and ignores bad input", () => {
    expect(homeSearchHref("/account/rent", { place: "", moveIn: "", stayMonths: 0 }, TODAY)).toBe("/account/rent");
    expect(homeSearchHref("/account/rent", { place: "", moveIn: "nope", stayMonths: 99 }, TODAY)).toBe("/account/rent");
  });
});

describe("searchRooms", () => {
  const rooms = [
    room({ id: "a", monthlyRent: 1200, availableDate: "2027-03-01" }),
    room({ id: "b", monthlyRent: 800 }),
    room({ id: "c", city: "Manchester", area: "Ancoats" }),
    room({ id: "d", minStayMonths: 12 }),
    room({ id: "e", applicationsState: "closed" }),
  ];
  const opts = { priceCurrency: "GBP", rates: null, today: TODAY };

  it("filters by place and stay like the website", () => {
    const f = { ...defaultFilters(TODAY), city: "london", stayMonths: 6 };
    // c is in Manchester, d needs 12 months; e is closed so it goes last.
    expect(searchRooms(rooms, f, opts).map((r) => r.id)).toEqual(["b", "a", "e"]);
  });

  it("puts rooms closed to applications last in best match", () => {
    const ids = searchRooms(rooms, defaultFilters(TODAY), opts).map((r) => r.id);
    expect(ids[ids.length - 1]).toBe("e");
  });

  it("sorts by price", () => {
    const f = { ...defaultFilters(TODAY), city: "london", sortBy: "plow" as const };
    expect(searchRooms(rooms, f, opts).map((r) => r.monthlyRent)).toEqual([800, 950, 950, 1200]);
  });
});

describe("labels", () => {
  it("names stays and dates as the design does", () => {
    expect(stayLabel(0)).toBe("1+ month");
    expect(stayLabel(3)).toBe("3 months");
    expect(stayLabel(1)).toBe("1 month");
    expect(stayLabel(7)).toBe("7 months");
    expect(stayLabel(500)).toBe("1+ month");
    expect(shortDate("2025-06-01")).toBe("1 Jun 2025");
    expect(shortDate("")).toBe("");
  });

  it("counts only the Filters sheet's choices", () => {
    expect(activeFilterCount(defaultFilters(TODAY))).toBe(0);
    expect(activeFilterCount({ ...defaultFilters(TODAY), price: "900", furnished: "yes", amenities: ["Wi-Fi", "Kitchen"] })).toBe(3);
  });
});

describe("roomFacts", () => {
  it("lists only what the listing states", () => {
    const facts = roomFacts({
      roomType: "Private room",
      guests: 1,
      bathroomType: "Shared",
      furnishedState: "yes",
      amenities: ["Wi-Fi", "Bills included"],
    });
    expect(facts.map((f) => f.label)).toEqual(["Private room", "1 tenant", "Shared bathroom", "Furnished", "Wi-Fi", "Bills included"]);
  });

  it("skips unknown furnishing, Wi-Fi and bills", () => {
    const facts = roomFacts({ roomType: "Studio", guests: 0, bathroomType: "Private", furnishedState: "unknown", amenities: ["Kitchen"] });
    expect(facts.map((f) => f.label)).toEqual(["Studio", "Private bathroom"]);
  });
});
