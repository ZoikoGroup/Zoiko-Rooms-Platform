/**
 * "Rooms near you first": once the person allows location, rooms close to them are shown
 * before the rest. A room is near when its map pin is within NEAR_RADIUS_KM, or (most rooms
 * have no pin yet) when its town is the town the person is in. Pure functions, covered by
 * near-me.test.ts.
 */

export interface Coords {
  latitude: number;
  longitude: number;
}

/** The town (and its wider area) at the person's position, from the reverse lookup. */
export interface NearPlace {
  locality: string;
  area?: string;
}

/** Rooms within this distance count as "near you". */
export const NEAR_RADIUS_KM = 30;

/** Great-circle distance in kilometres. */
export function distanceKm(a: Coords, b: Coords): number {
  const rad = (d: number) => (d * Math.PI) / 180;
  const dLat = rad(b.latitude - a.latitude);
  const dLng = rad(b.longitude - a.longitude);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.latitude)) * Math.cos(rad(b.latitude)) * Math.sin(dLng / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.min(1, Math.sqrt(h)));
}

function coordsOf(r: { latitude?: number | null; longitude?: number | null }): Coords | null {
  return typeof r.latitude === "number" && typeof r.longitude === "number" && Number.isFinite(r.latitude) && Number.isFinite(r.longitude)
    ? { latitude: r.latitude, longitude: r.longitude }
    : null;
}

/** "Bengaluru", " bengaluru ", "BENGALURU" are one town. */
function norm(s: string | null | undefined): string {
  return (s ?? "").toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
}

function sameTown(room: { city?: string; area?: string }, place: NearPlace | null): boolean {
  const town = norm(place?.locality);
  if (!town) return false;
  const city = norm(room.city);
  if (city && city === town) return true;
  // "Shoreditch, London" style areas: the town as a whole word.
  return ` ${norm(room.area)} `.includes(` ${town} `);
}

type Placed = { latitude?: number | null; longitude?: number | null; city?: string; area?: string };

/**
 * Split rooms (already sorted the way the person chose) into the ones near the person,
 * nearest first, and all the others in their original order. `distanceKm` is null for a
 * room that is near because it is in the same town but has no map pin.
 */
export function splitNearMe<T extends Placed>(
  rooms: T[],
  me: Coords,
  place: NearPlace | null = null,
  radiusKm = NEAR_RADIUS_KM,
): { near: (T & { distanceKm: number | null })[]; rest: T[] } {
  const near: (T & { distanceKm: number | null })[] = [];
  const rest: T[] = [];
  for (const r of rooms) {
    const c = coordsOf(r);
    const d = c ? distanceKm(me, c) : null;
    if (d !== null && d <= radiusKm) near.push({ ...r, distanceKm: d });
    else if (d === null && sameTown(r, place)) near.push({ ...r, distanceKm: null });
    else rest.push(r);
  }
  // Pinned rooms by distance first, then same-town rooms in their original order.
  near.sort((a, b) => (a.distanceKm ?? Infinity) - (b.distanceKm ?? Infinity));
  return { near, rest };
}

/** "Under 1 km away", "5 km away", or "In Pune" for a same-town room without a pin. */
export function distanceLabel(km: number | null, town?: string): string | undefined {
  if (km === null) return town ? `In ${town}` : undefined;
  if (km < 1) return "Under 1 km away";
  return `${Math.round(km)} km away`;
}
