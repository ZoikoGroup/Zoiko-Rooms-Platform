import { describe, expect, it } from "vitest";
import { distanceKm, distanceLabel, splitNearMe } from "@/lib/app/near-me";

const shoreditch = { latitude: 51.5245, longitude: -0.0787 };
const camden = { latitude: 51.539, longitude: -0.1426 };
const manchester = { latitude: 53.4808, longitude: -2.2426 };

describe("near me", () => {
  it("measures distance in km", () => {
    expect(distanceKm(shoreditch, camden)).toBeGreaterThan(4);
    expect(distanceKm(shoreditch, camden)).toBeLessThan(6);
    expect(distanceKm(shoreditch, manchester)).toBeGreaterThan(250);
  });

  it("puts nearby rooms first, nearest first, and keeps the others in order", () => {
    const rooms = [
      { id: "far", ...manchester },
      { id: "camden", ...camden },
      { id: "nopin", latitude: null, longitude: null },
      { id: "shoreditch", ...shoreditch },
    ];
    const { near, rest } = splitNearMe(rooms, { latitude: 51.525, longitude: -0.08 });
    expect(near.map((r) => r.id)).toEqual(["shoreditch", "camden"]);
    expect(rest.map((r) => r.id)).toEqual(["far", "nopin"]);
  });

  it("counts rooms without a pin as near when they are in the person's town", () => {
    const rooms = [
      { id: "mumbai", city: "Mumbai", latitude: null, longitude: null },
      { id: "pune1", city: "PUNE", latitude: null, longitude: null },
      { id: "area", city: "", area: "Kothrud, Pune", latitude: null, longitude: null },
      { id: "punepin", city: "Pune", latitude: 18.52, longitude: 73.85 },
      { id: "punefar", city: "Pune", ...manchester },
    ];
    const { near, rest } = splitNearMe(rooms, { latitude: 18.53, longitude: 73.86 }, { locality: "Pune" });
    expect(near.map((r) => r.id)).toEqual(["punepin", "pune1", "area"]);
    expect(near[0].distanceKm).not.toBeNull();
    expect(near[1].distanceKm).toBeNull();
    // A pinned room far away is not near just because its town name matches.
    expect(rest.map((r) => r.id)).toEqual(["mumbai", "punefar"]);
  });

  it("does not match part of a word", () => {
    const { near } = splitNearMe([{ id: "x", area: "Punekar Lane, Mumbai", latitude: null, longitude: null }], shoreditch, { locality: "Pune" });
    expect(near).toEqual([]);
  });

  it("labels distances", () => {
    expect(distanceLabel(0.4)).toBe("Under 1 km away");
    expect(distanceLabel(4.6)).toBe("5 km away");
    expect(distanceLabel(null, "Pune")).toBe("In Pune");
    expect(distanceLabel(null)).toBeUndefined();
  });
});
