"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Bath, BedDouble, ChevronLeft, ChevronRight, Heart, MapPin, Share2, ShieldCheck, Sofa, Users, Wifi, Receipt, SearchX } from "lucide-react";
import { AppButton, AppEmpty, AppError, AppLoading, BackButton, formatMoney, VerifiedBadges } from "@/components/app/ui";
import { HeartButton } from "@/components/app/discovery/RoomCard";
import { ShareSheet } from "@/components/app/ShareSheet";
import { useSavedRooms } from "@/components/app/discovery/useSavedRooms";
import { mapListingToFindARoomItem, type FindARoomItem } from "@/components/user/RentBrowser";
import { ApiError } from "@/lib/api-client";
import { isApplicationOpen } from "@/lib/applications";
import { roomFacts, shortDate, type RoomFactKey } from "@/lib/app/discovery-search";
import { shareLink } from "@/lib/app/share";
import { getCurrentUser } from "@/lib/user-auth";
import { errorMessage, getPublicListing, listRentalApplications } from "@/lib/user-api";
import type { PublicListing } from "@/lib/types";
import { cn, todayIsoDate } from "@/lib/utils";

const FACT_ICONS: Record<RoomFactKey, React.ComponentType<{ className?: string }>> = {
  type: BedDouble,
  tenants: Users,
  bathroom: Bath,
  furnished: Sofa,
  wifi: Wifi,
  bills: Receipt,
};

/** Screen 6 "Room details". `public` = /listings/{id} for people who aren't signed in. */
export function RoomDetails({ listingId, variant = "account" }: { listingId: string; variant?: "account" | "public" }) {
  const [listing, setListing] = useState<PublicListing | null>(null);
  const [room, setRoom] = useState<FindARoomItem | null>(null);
  const [applied, setApplied] = useState(false);
  const [error, setError] = useState("");
  const [notFound, setNotFound] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [photo, setPhoto] = useState(0);
  const { saved, toggle, error: saveError } = useSavedRooms();

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    setNotFound(false);
    try {
      const found = await getPublicListing(listingId);
      setListing(found);
      setRoom(mapListingToFindARoomItem(found, 0));
      const signedIn = variant === "account" || (await getCurrentUser()) !== null;
      if (signedIn) {
        const apps = await listRentalApplications().catch(() => []);
        setApplied(apps.some((a) => String(a.listingId) === listingId && isApplicationOpen(a)));
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setNotFound(true);
      else setError(errorMessage(err, "Couldn't load this room. Check your connection and try again."));
    } finally {
      setLoading(false);
    }
  }, [listingId, variant]);

  useEffect(() => {
    load();
  }, [load]);

  const base = variant === "public" ? "/listings" : "/account/rent";
  const id = encodeURIComponent(listingId);

  if (loading) return <AppLoading label="Loading room…" />;
  if (notFound)
    return (
      <div className="app-screen px-4 pt-3">
        <BackButton to={variant === "public" ? "/find-a-room" : "/account/rent"} />
        <AppEmpty icon={<SearchX />} title="This room isn't available" text="It may have been let or taken off Zoiko Rooms." action={<AppButton href={variant === "public" ? "/find-a-room" : "/account/rent"}>Find other rooms</AppButton>} />
      </div>
    );
  if (error || !listing || !room)
    return (
      <div className="app-screen px-4 pt-3">
        <BackButton />
        <AppError message={error || "Couldn't load this room."} onRetry={load} />
      </div>
    );

  const facts = roomFacts({ ...room, guests: listing.guests, hasEnsuite: listing.hasEnsuite });
  const isSaved = !!saved?.has(listingId);
  const available = room.availableDate <= todayIsoDate() ? "Available now" : `Available from ${shortDate(room.availableDate)}`;

  const shareUrl = typeof window === "undefined" ? "" : window.location.origin + `/listings/${id}`;
  const share = async () => {
    if ((await shareLink(room.title, shareUrl)) === "fallback") setShareOpen(true);
  };

  return (
    <div className="app-screen flex min-h-full flex-col bg-white dark:bg-slate-950">
      <div className="relative">
        {/* One photo at a time with previous / next buttons: no sideways scrolling in the app. */}
        <div className="relative aspect-[4/3] overflow-hidden bg-slate-100 dark:bg-white/5">
          {room.photos[photo] && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={room.photos[photo]} alt={photo === 0 ? room.title : ""} className="h-full w-full object-cover" />
          )}
          {room.photos.length > 1 && (
            <>
              <button
                type="button"
                aria-label="Previous photo"
                onClick={() => setPhoto((p) => (p - 1 + room.photos.length) % room.photos.length)}
                className="absolute left-3 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-full bg-white/90 text-primary-700 shadow-sm dark:bg-slate-900/80 dark:text-white"
              >
                <ChevronLeft className="h-5 w-5" />
              </button>
              <button
                type="button"
                aria-label="Next photo"
                onClick={() => setPhoto((p) => (p + 1) % room.photos.length)}
                className="absolute right-3 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-full bg-white/90 text-primary-700 shadow-sm dark:bg-slate-900/80 dark:text-white"
              >
                <ChevronRight className="h-5 w-5" />
              </button>
            </>
          )}
        </div>
        <div className="absolute inset-x-0 top-0 flex items-center justify-between p-3">
          <span className="rounded-full bg-white/95 shadow-sm dark:bg-slate-900/90">
            <BackButton to={undefined} />
          </span>
          <div className="flex gap-2">
            <button type="button" aria-label="Share this room" onClick={share} className="flex h-10 w-10 items-center justify-center rounded-full bg-white/95 text-primary-700 shadow-sm dark:bg-slate-900/90 dark:text-white">
              <Share2 className="h-5 w-5" />
            </button>
            {saved !== undefined && <HeartButton size="lg" saved={isSaved} onToggle={() => toggle(listingId)} />}
          </div>
        </div>
        {room.photos.length > 1 && (
          <span className="absolute bottom-3 right-3 rounded-full bg-slate-900/70 px-2 py-0.5 text-[11px] font-semibold text-white">
            {photo + 1} / {room.photos.length}
          </span>
        )}
      </div>

      <div className="flex-1 px-4 pt-4 pb-6">
        <h1 className="font-heading text-xl font-bold leading-snug text-primary-700 dark:text-white">{room.title}</h1>
        <div className="mt-1 text-lg">
          <span className="font-extrabold text-primary-700 dark:text-white">{formatMoney(room.monthlyRent, room.currency)}</span>
          <span className="text-sm text-slate-500 dark:text-slate-400"> / month</span>
        </div>
        <div className="text-sm text-slate-500 dark:text-slate-400">
          Minimum {room.minStayMonths} {room.minStayMonths === 1 ? "month" : "months"} · {available}
        </div>
        <div className="mt-3">
          <VerifiedBadges />
        </div>
        {room.area && (
          <div className="mt-3 flex items-start gap-1.5 text-sm text-slate-600 dark:text-slate-300">
            <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
            <span>{[room.area, room.area.toLowerCase().includes(room.city.toLowerCase()) ? "" : room.city].filter(Boolean).join(", ")}</span>
          </div>
        )}

        <ul className="mt-4 grid grid-cols-3 gap-x-2 gap-y-3 border-y border-slate-100 py-4 dark:border-white/10">
          {facts.map((f) => {
            const Icon = FACT_ICONS[f.key];
            return (
              <li key={f.key} className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300">
                <Icon className="h-4 w-4 shrink-0 text-primary-700 dark:text-primary-200" />
                <span className="min-w-0 truncate">{f.label}</span>
              </li>
            );
          })}
        </ul>

        <Link
          href={`${base}/${id}/passport`}
          className="mt-4 flex items-center gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 p-3 dark:border-emerald-500/30 dark:bg-emerald-500/10"
        >
          <ShieldCheck className="h-6 w-6 shrink-0 text-emerald-600 dark:text-emerald-300" />
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-semibold text-slate-800 dark:text-white">Room Passport</span>
            <span className="block text-xs text-slate-600 dark:text-slate-300">See what was checked before this room was listed</span>
          </span>
          <ChevronRight className="h-4 w-4 text-slate-400" />
        </Link>

        {room.description && (
          <>
            <h2 className="mt-5 text-[15px] font-bold text-primary-700 dark:text-white">About this room</h2>
            <p className="mt-1.5 whitespace-pre-line text-sm leading-relaxed text-slate-600 dark:text-slate-300">{room.description}</p>
          </>
        )}

        {room.amenities.length > 0 && (
          <>
            <h2 className="mt-5 text-[15px] font-bold text-primary-700 dark:text-white">What&apos;s included</h2>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {room.amenities.map((a) => (
                <span key={a} className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600 dark:bg-white/10 dark:text-slate-300">
                  {a}
                </span>
              ))}
            </div>
          </>
        )}

        {listing.ownerName && <p className="mt-5 text-xs text-slate-500 dark:text-slate-400">Listed by {listing.ownerName}</p>}
        {saveError && <p className="mt-3 text-xs text-accent-600">{saveError}</p>}
      </div>

      <div className="zr-bottom-bar sticky bottom-[var(--zr-tabbar,0px)] z-10 flex gap-3 border-t border-slate-100 bg-white/95 px-4 py-3 backdrop-blur dark:border-white/10 dark:bg-slate-950/95">
        <AppButton tone="outline" full={false} className="w-28 shrink-0" onClick={() => toggle(listingId)} disabled={saved === undefined}>
          <Heart className={cn("h-4 w-4", isSaved && "fill-current")} />
          {isSaved ? "Saved" : "Save"}
        </AppButton>
        {applied ? (
          <AppButton tone="primary" href="/account/applications">
            View application
          </AppButton>
        ) : room.applicationsState === "closed" ? (
          <AppButton tone="accent" disabled>
            Applications closed
          </AppButton>
        ) : (
          <AppButton tone="accent" href={`/account/rent/${id}/apply`}>
            Apply to rent
          </AppButton>
        )}
      </div>
      <ShareSheet open={shareOpen} title={room.title} url={shareUrl} onClose={() => setShareOpen(false)} />
    </div>
  );
}
