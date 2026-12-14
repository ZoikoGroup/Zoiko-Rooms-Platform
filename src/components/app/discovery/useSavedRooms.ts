"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { loadSavedIds } from "@/lib/app/discovery-api";
import { errorMessage, saveListing, unsaveListing } from "@/lib/user-api";

/**
 * Saved-room hearts. `saved` is undefined while loading and null when nobody is signed
 * in; then a tap sends the person to sign in and back to this page.
 */
export function useSavedRooms() {
  const router = useRouter();
  const [saved, setSaved] = useState<Set<string> | null | undefined>(undefined);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    loadSavedIds().then((ids) => {
      if (!cancelled) setSaved(ids);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const toggle = useCallback(
    async (listingId: string) => {
      if (saved === null) {
        const here = `${window.location.pathname}${window.location.search}`;
        router.push(`/account/login?next=${encodeURIComponent(here.startsWith("/account/") ? here : "/account/saved")}`);
        return;
      }
      if (!saved) return;
      const wasSaved = saved.has(listingId);
      const flip = (on: boolean) =>
        setSaved((prev) => {
          if (!prev) return prev;
          const next = new Set(prev);
          if (on) next.add(listingId);
          else next.delete(listingId);
          return next;
        });
      flip(!wasSaved);
      setError("");
      try {
        if (wasSaved) await unsaveListing(listingId);
        else await saveListing(listingId);
      } catch (err) {
        flip(wasSaved);
        setError(errorMessage(err, wasSaved ? "Couldn't remove this room. Try again." : "Couldn't save this room. Try again."));
      }
    },
    [saved, router],
  );

  return { saved, toggle, error, clearError: () => setError("") };
}
