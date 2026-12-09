"use client";

import { useCallback, useEffect, useState } from "react";
import { Heart } from "lucide-react";
import { AppButton, AppEmpty, AppError, AppLoading, AppScreen } from "@/components/app/ui";
import { RoomCard } from "@/components/app/discovery/RoomCard";
import { mapListingToFindARoomItem } from "@/components/user/RentBrowser";
import { errorMessage, listSavedListings, unsaveListing, type SavedListing } from "@/lib/user-api";
import { shortDate } from "@/lib/app/discovery-search";

/** The "Saved" tab: rooms the person hearted, newest first; ones no longer listed can be removed. */
export function SavedRooms() {
  const [items, setItems] = useState<SavedListing[] | null>(null);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");

  const load = useCallback(async () => {
    setError("");
    setItems(null);
    try {
      setItems(await listSavedListings());
    } catch (err) {
      setError(errorMessage(err, "Couldn't load your saved rooms. Try again."));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const remove = async (id: string) => {
    const before = items;
    setItems((prev) => prev?.filter((s) => s.listingId !== id) ?? prev);
    setActionError("");
    try {
      await unsaveListing(id);
    } catch (err) {
      setItems(before);
      setActionError(errorMessage(err, "Couldn't remove this room. Try again."));
    }
  };

  return (
    <AppScreen title="Saved rooms" back subtitle={items && items.length > 0 ? `${items.length} saved ${items.length === 1 ? "room" : "rooms"}` : undefined}>
      {error ? (
        <AppError message={error} onRetry={load} />
      ) : !items ? (
        <AppLoading />
      ) : items.length === 0 ? (
        <AppEmpty
          icon={<Heart />}
          title="No saved rooms yet"
          text="Tap the heart on a room to keep it here."
          action={<AppButton href="/account/rent">Search rooms</AppButton>}
        />
      ) : (
        <div className="space-y-3">
          {actionError && <p className="text-xs text-accent-600">{actionError}</p>}
          {items.map((s, idx) => {
            if (!s.available || !s.listing) {
              return (
                <div key={s.listingId} className="flex items-center justify-between gap-3 rounded-2xl border border-dashed border-slate-300 p-4 dark:border-white/15">
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-slate-700 dark:text-slate-200">No longer available</div>
                    <div className="text-xs text-slate-500">Saved {shortDate(s.savedAt)}</div>
                  </div>
                  <AppButton tone="ghost" full={false} className="h-9 px-3 text-sm" onClick={() => remove(s.listingId)}>
                    Remove
                  </AppButton>
                </div>
              );
            }
            const r = mapListingToFindARoomItem(s.listing, idx);
            return (
              <RoomCard
                key={s.listingId}
                href={`/account/rent/${encodeURIComponent(s.listingId)}`}
                title={r.title}
                photo={r.photos[0]}
                rent={r.monthlyRent}
                currency={r.currency}
                minStayMonths={r.minStayMonths}
                saved
                onToggleSave={() => remove(s.listingId)}
              />
            );
          })}
        </div>
      )}
    </AppScreen>
  );
}
