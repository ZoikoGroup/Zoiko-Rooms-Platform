"use client";

import { useCallback, useEffect, useState } from "react";
import { Building2, FileCheck2, Fingerprint, Home, Info, MapPinned, UserRoundCheck } from "lucide-react";
import { AppCard, AppError, AppLoading, AppScreen, CheckDot, Divided, Notice, SectionTitle, formatMoney } from "@/components/app/ui";
import { mapListingToFindARoomItem, type FindARoomItem } from "@/components/user/RentBrowser";
import { errorMessage, getPublicListing } from "@/lib/user-api";
import { getRoomPassport, type PassportCheckKey, type PassportEvidenceKey, type RoomPassportData } from "@/lib/app/discovery-api";
import { formatDate } from "@/lib/utils";

/** The three publication checks (backend crud/listing.py publication_gate_failures). */
const CHECKS: Record<PassportCheckKey, { icon: typeof Fingerprint; title: string; text: string }> = {
  identity: { icon: Fingerprint, title: "Identity verified", text: "Government ID checked" },
  property: { icon: Home, title: "Property verified", text: "Address, ownership and safety checks completed" },
  authority: { icon: Building2, title: "Authority to list verified", text: "Provider has legal authority to offer this room" },
};

const EVIDENCE: Record<PassportEvidenceKey, { icon: typeof Fingerprint; title: string }> = {
  provider_declared: { icon: UserRoundCheck, title: "Provider declared" },
  address_checked: { icon: MapPinned, title: "Address and location check" },
  document_reviewed: { icon: FileCheck2, title: "Document review" },
};

/** Screen 7 "Room Passport": the room's checks with dates, and the evidence behind them. */
export function RoomPassport({ listingId, variant = "account" }: { listingId: string; variant?: "account" | "public" }) {
  const [room, setRoom] = useState<FindARoomItem | null>(null);
  const [passport, setPassport] = useState<RoomPassportData | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    setRoom(null);
    setPassport(null);
    try {
      const [listing, pass] = await Promise.all([getPublicListing(listingId), getRoomPassport(listingId)]);
      setRoom(mapListingToFindARoomItem(listing, 0));
      setPassport(pass);
    } catch (err) {
      setError(errorMessage(err, "Couldn't load this room's passport. Try again."));
    }
  }, [listingId]);

  useEffect(() => {
    load();
  }, [load]);

  const back = `${variant === "public" ? "/listings" : "/account/rent"}/${encodeURIComponent(listingId)}`;

  return (
    <AppScreen back={back} title="Room Passport" subtitle="Verified evidence for a safer, clearer rental journey.">
      {error ? (
        <AppError message={error} onRetry={load} />
      ) : !room || !passport ? (
        <AppLoading />
      ) : (
        <>
          <AppCard href={back} className="flex items-center gap-3 p-3">
            {room.photos[0] && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={room.photos[0]} alt="" className="h-14 w-16 shrink-0 rounded-lg object-cover" />
            )}
            <span className="min-w-0">
              <span className="block truncate text-sm font-semibold text-slate-800 dark:text-white">{room.title}</span>
              <span className="block truncate text-xs text-slate-500 dark:text-slate-400">{room.area}</span>
              <span className="block text-xs font-semibold text-primary-700 dark:text-white">{formatMoney(room.monthlyRent, room.currency)} / month</span>
            </span>
          </AppCard>

          <AppCard className="mt-4 py-1">
            <Divided>
              {passport.checks.map((c) => {
                const { icon: Icon, title, text } = CHECKS[c.key];
                return (
                  <div key={c.key} className="flex items-start gap-3 py-3">
                    <span
                      className={
                        c.verified
                          ? "relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-300"
                          : "relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-slate-400 dark:bg-white/10"
                      }
                    >
                      <Icon className="h-5 w-5" />
                      {c.verified && <CheckDot className="absolute -bottom-1 -right-1 h-4 w-4 ring-2 ring-white dark:ring-slate-900" />}
                    </span>
                    <div className="min-w-0">
                      <div className={c.verified ? "text-sm font-semibold text-slate-800 dark:text-white" : "text-sm font-semibold text-slate-500"}>
                        {c.verified ? title : title.replace(" verified", "")}
                      </div>
                      <div className="mt-0.5 text-xs leading-snug text-slate-500 dark:text-slate-400">
                        {c.verified ? text : "No current check on record"}
                      </div>
                      {c.verified && c.verifiedAt && <div className="mt-0.5 text-[11px] text-slate-400">{formatDate(c.verifiedAt)}</div>}
                    </div>
                  </div>
                );
              })}
            </Divided>
          </AppCard>

          {passport.evidence.length > 0 && (
            <>
              <SectionTitle>Additional evidence</SectionTitle>
              <AppCard className="py-1">
                <Divided>
                  {passport.evidence.map((e) => {
                    const { icon: Icon, title } = EVIDENCE[e.key] ?? EVIDENCE.provider_declared;
                    return (
                      <div key={e.key} className="flex items-start gap-3 py-3">
                        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary-50 text-primary-700 dark:bg-primary-500/20 dark:text-primary-200">
                          <Icon className="h-4 w-4" />
                        </span>
                        <div className="min-w-0">
                          <div className="text-sm font-semibold text-slate-800 dark:text-white">{title}</div>
                          <div className="mt-0.5 text-xs leading-snug text-slate-500 dark:text-slate-400">{e.detail}</div>
                          {e.at && <div className="mt-0.5 text-[11px] text-slate-400">{formatDate(e.at)}</div>}
                        </div>
                      </div>
                    );
                  })}
                </Divided>
              </AppCard>
            </>
          )}

          <div className="mt-4">
            <Notice icon={<Info />}>
              Zoiko Rooms checks identity, property and authority before a room can be published, and again every time it is
              re-published or resumed. A room whose check has expired or been withdrawn comes off the site.
            </Notice>
          </div>
        </>
      )}
    </AppScreen>
  );
}
