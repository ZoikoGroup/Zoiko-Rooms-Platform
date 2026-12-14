"use client";

import { useCallback, useEffect, useState } from "react";
import type { Coords, NearPlace } from "@/lib/app/near-me";
import { reverseLocation } from "@/lib/property-verification";
import { isAndroidAppUserAgent } from "@/lib/app-view";

const DENIED_KEY = "zr_near_me_denied";

export type NearMeState =
  "idle" | "locating" | "ready" | "denied" | "unavailable";

/**
 * The person's position for "Rooms near you", plus the town there (most rooms have a town
 * but no map pin yet). When location is already allowed (the Android app asks on first
 * launch) it is read straight away; otherwise nothing is asked until the person taps
 * "Show rooms near me". The town lookup needs a signed-in person; without it only rooms
 * with a map pin can count as near.
 */
export function useNearMe({
  lookUpTown = true,
}: { lookUpTown?: boolean } = {}) {
  const [coords, setCoords] = useState<Coords | null>(null);
  const [place, setPlace] = useState<NearPlace | null>(null);
  const [state, setState] = useState<NearMeState>("idle");

  const locate = useCallback(() => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setState("unavailable");
      return;
    }
    setState("locating");
    const found = async (pos: GeolocationPosition) => {
      const here = {
        latitude: pos.coords.latitude,
        longitude: pos.coords.longitude,
      };
      if (lookUpTown) {
        try {
          const res = await reverseLocation(here);
          if (res.found && res.address?.locality)
            setPlace({
              locality: res.address.locality,
              area: res.address.administrativeArea,
            });
        } catch {
          // Town unknown: rooms with a map pin still sort by distance.
        }
      }
      setCoords(here);
      setState("ready");
    };
    const failed = (err: GeolocationPositionError) => {
      if (err.code === err.PERMISSION_DENIED) {
        try {
          sessionStorage.setItem(DENIED_KEY, "1");
        } catch {}
      }
      setState(err.code === err.PERMISSION_DENIED ? "denied" : "unavailable");
    };
    // A quick network-based position first; phones without one (or indoors) use GPS.
    navigator.geolocation.getCurrentPosition(
      found,
      (err) =>
        err.code === err.PERMISSION_DENIED
          ? failed(err)
          : navigator.geolocation.getCurrentPosition(found, failed, {
              enableHighAccuracy: true,
              maximumAge: 10 * 60 * 1000,
              timeout: 20000,
            }),
      { enableHighAccuracy: false, maximumAge: 10 * 60 * 1000, timeout: 6000 },
    );
  }, [lookUpTown]);

  useEffect(() => {
    let cancelled = false;
    // The Android app asks for location on first launch; its WebView then still reports
    // "prompt" here, so just read the position (no extra prompt once it is allowed).
    // Refused once in this visit: don't ask again on every Search.
    if (
      typeof navigator !== "undefined" &&
      isAndroidAppUserAgent(navigator.userAgent)
    ) {
      let refused = false;
      try {
        refused = sessionStorage.getItem(DENIED_KEY) === "1";
      } catch {}
      if (refused) setState("denied");
      else locate();
      return;
    }
    const perms =
      typeof navigator !== "undefined" ? navigator.permissions : undefined;
    if (!perms?.query) return;
    perms
      .query({ name: "geolocation" as PermissionName })
      .then((status) => {
        if (cancelled) return;
        if (status.state === "granted") locate();
        else if (status.state === "denied") setState("denied");
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [locate]);

  return { coords, place, state, locate };
}
