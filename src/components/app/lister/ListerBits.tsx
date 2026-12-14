"use client";

import Link from "next/link";
import { BadgeCheck, FileText, ImageOff, MessageSquare, Repeat, ShieldAlert } from "lucide-react";
import { AppCard, Chip, IconTile, formatMoney } from "@/components/app/ui";
import type { HostedListing } from "@/lib/types";
import { listingStatus, monthlyRent, timeAgo, type ActivityItem } from "@/lib/app/lister-logic";
import { resolveImageUrl } from "@/lib/utils";

/** A listing as a card: photo, name, area, status chip, monthly rent. */
export function ListingCard({ listing, href }: { listing: HostedListing; href?: string }) {
  const status = listingStatus(listing.state);
  const photo = resolveImageUrl(listing.images?.[0]);
  return (
    <AppCard href={href ?? `/account/host/listings/${encodeURIComponent(listing.id)}`} className="flex gap-3 p-3">
      <div className="h-20 w-24 shrink-0 overflow-hidden rounded-xl bg-slate-100 dark:bg-white/10">
        {photo ? (
          // eslint-disable-next-line @next/next/no-img-element -- host photos come from several origins
          <img src={photo} alt="" className="h-full w-full object-cover" />
        ) : (
          <div className="flex h-full w-full items-center justify-center text-slate-400">
            <ImageOff className="h-5 w-5" />
          </div>
        )}
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-semibold text-slate-800 dark:text-white">{listing.name || "Untitled room"}</div>
        <div className="truncate text-xs text-slate-500 dark:text-slate-400">{[listing.location, listing.city].filter(Boolean).join(", ")}</div>
        <div className="mt-1 text-sm">
          <span className="font-bold text-primary-700 dark:text-white">{formatMoney(monthlyRent(listing), listing.currency || "GBP")}</span>
          <span className="text-xs text-slate-500"> / month</span>
        </div>
        <div className="mt-1.5">
          <Chip tone={status.tone} icon={status.tone === "success"}>
            {status.label}
          </Chip>
        </div>
      </div>
    </AppCard>
  );
}

const ACTIVITY_ICON = {
  application: <FileText />,
  decision: <BadgeCheck />,
  message: <MessageSquare />,
  sublet: <Repeat />,
  listing: <ShieldAlert />,
};

const ACTIVITY_TONE = {
  application: "accent",
  decision: "success",
  message: "primary",
  sublet: "primary",
  listing: "accent",
} as const;

/** One row of "Recent activity": icon tile, title, detail, time. */
export function ActivityRow({ item }: { item: ActivityItem }) {
  return (
    <Link href={item.href} className="flex items-start gap-3 py-3">
      <IconTile tone={ACTIVITY_TONE[item.kind]}>{ACTIVITY_ICON[item.kind]}</IconTile>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="text-sm font-semibold text-slate-800 dark:text-white">{item.title}</span>
          {item.unread && <span className="h-2 w-2 rounded-full bg-accent-600" aria-label="Unread" />}
        </div>
        <div className="truncate text-xs text-slate-500 dark:text-slate-400">{item.detail}</div>
      </div>
      <span className="shrink-0 pt-0.5 text-[11px] text-slate-400">{timeAgo(item.at)}</span>
    </Link>
  );
}
