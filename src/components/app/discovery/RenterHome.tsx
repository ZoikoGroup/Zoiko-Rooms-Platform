"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { CalendarDays, FileText, Headphones, MapPin, Menu, MessageCircle, ShieldCheck } from "lucide-react";
import { AppButton, AppCard, AppHero, IconButton } from "@/components/app/ui";
import { useAppShell } from "@/components/app/AppShellContext";
import { Logo } from "@/components/ui/Logo";
import { useUserSession } from "@/components/user/UserSessionContext";
import { homeSearchHref, STAY_OPTIONS } from "@/lib/app/discovery-search";
import { profilePhotoUrl } from "@/lib/user-api";
import { todayIsoDate } from "@/lib/utils";

const TRUST = [
  { icon: ShieldCheck, label: "Verified profiles", href: "/account/identity" },
  { icon: FileText, label: "Clear records", href: "/account/rentals" },
  { icon: MessageCircle, label: "Secure communication", href: "/account/messages" },
  { icon: Headphones, label: "Support when needed", href: "/account/support" },
];

function initials(name: string) {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((p) => p[0]?.toUpperCase())
      .join("") || "Me"
  );
}

/** Screen 4 "Renter Home": menu, logo, avatar, hero, search card and the four promises. */
export function RenterHome() {
  const router = useRouter();
  const { openMenu } = useAppShell();
  const { user } = useUserSession();
  const today = todayIsoDate();
  const [place, setPlace] = useState("");
  const [moveIn, setMoveIn] = useState("");
  const [stay, setStay] = useState(0);

  return (
    <div className="min-h-full bg-white dark:bg-slate-950">
      <header className="flex items-center gap-2 px-4 pt-3 pb-2">
        <IconButton label="Open menu" onClick={openMenu}>
          <Menu className="h-6 w-6" />
        </IconButton>
        <Logo href="/account" imgClassName="h-7 w-auto object-contain" />
        <Link
          href="/account/menu"
          aria-label="Your account"
          className="ml-auto flex h-9 w-9 items-center justify-center overflow-hidden rounded-full bg-primary-100 text-xs font-bold text-primary-700 dark:bg-primary-500/30 dark:text-white"
        >
          {user?.hasAvatar ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={profilePhotoUrl(user.avatarUpdatedAt)} alt="" className="h-full w-full object-cover" />
          ) : (
            initials(user?.fullName ?? "")
          )}
        </Link>
      </header>

      <div className="px-4 pb-8">
        <AppHero
          className="mt-3"
          title={
            <>
              Find a verified
              <br />
              room you can trust.
            </>
          }
          subtitle="Search private rooms for 30 nights or longer, connect safely with providers, and keep a clear record from application to move-out."
        />

        <form
          className="mt-5 space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            router.push(homeSearchHref("/account/rent", { place, moveIn, stayMonths: stay }, today));
          }}
        >
          <label className="flex h-12 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 focus-within:border-primary-500 dark:border-white/15 dark:bg-slate-900">
            <MapPin className="h-5 w-5 shrink-0 text-slate-400" />
            <span className="sr-only">Where</span>
            <input
              value={place}
              onChange={(e) => setPlace(e.target.value)}
              placeholder="City, neighbourhood, or address"
              enterKeyHint="search"
              className="min-w-0 flex-1 bg-transparent text-sm text-slate-800 outline-none placeholder:text-slate-400 dark:text-white"
            />
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 dark:border-white/15 dark:bg-slate-900">
              <span className="block text-[11px] text-slate-500 dark:text-slate-400">Move-in date</span>
              <span className="flex items-center gap-1.5">
                <input
                  type="date"
                  value={moveIn}
                  min={today}
                  onChange={(e) => setMoveIn(e.target.value)}
                  className="h-7 min-w-0 flex-1 bg-transparent text-sm text-slate-800 outline-none dark:text-white dark:[color-scheme:dark]"
                />
                <CalendarDays className="pointer-events-none h-4 w-4 shrink-0 text-slate-400" />
              </span>
            </label>
            <label className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 dark:border-white/15 dark:bg-slate-900">
              <span className="block text-[11px] text-slate-500 dark:text-slate-400">Length of stay</span>
              <select
                value={stay}
                onChange={(e) => setStay(Number(e.target.value))}
                className="h-7 w-full bg-transparent text-sm text-slate-800 outline-none dark:bg-slate-900 dark:text-white"
              >
                {STAY_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <AppButton type="submit">Search rooms</AppButton>
        </form>

        <div className="mt-6 grid grid-cols-4 gap-2">
          {TRUST.map(({ icon: Icon, label, href }) => (
            <Link key={label} href={href} className="flex flex-col items-center gap-1.5 text-center">
              <span className="flex h-11 w-11 items-center justify-center rounded-full bg-emerald-50 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-300">
                <Icon className="h-5 w-5" />
              </span>
              <span className="text-[11px] font-medium leading-tight text-slate-600 dark:text-slate-300">{label}</span>
            </Link>
          ))}
        </div>

        <AppCard href="/account/saved" className="mt-6 flex items-center justify-between">
          <span className="text-sm font-semibold text-primary-700 dark:text-white">Your saved rooms</span>
          <span className="text-xs text-slate-500">View</span>
        </AppCard>
      </div>
    </div>
  );
}
