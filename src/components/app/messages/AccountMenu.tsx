"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { CreditCard, FileText, HelpCircle, Lock, LogOut, Receipt, Settings, ShieldCheck, UserRound } from "lucide-react";
import { AppCard, AppScreen, Chip, Divided, ListRow, SectionTitle } from "@/components/app/ui";
import { ThemePicker } from "@/components/ui/ThemePicker";
import { useUserSession } from "@/components/user/UserSessionContext";
import { profilePhotoUrl } from "@/lib/user-api";
import { userLogout } from "@/lib/user-auth";
import { readTabMode, writeTabMode, type AppTabMode } from "@/lib/app-view";
import { initials } from "@/lib/app/comms-api";
import { cn } from "@/lib/utils";

const LEGAL = [
  { label: "Privacy notice", href: "https://zoikorooms.com/legal/privacy-notice" },
  { label: "Terms of use", href: "https://zoikorooms.com/legal/terms-of-use" },
];

/** App "Account" tab: who you are, renter/landlord switch, and everything else. */
export function AccountMenu() {
  const router = useRouter();
  const { user, identityVerified } = useUserSession();
  const [mode, setMode] = useState<AppTabMode>("renter");
  const [photoFailed, setPhotoFailed] = useState(false);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => setMode(readTabMode()), []);

  function switchTo(next: AppTabMode) {
    if (next === mode) return;
    writeTabMode(next);
    setMode(next);
    router.push(next === "lister" ? "/account/host" : "/account");
  }

  async function signOut() {
    setSigningOut(true);
    try {
      await userLogout();
    } finally {
      router.replace("/account/login");
      router.refresh();
    }
  }

  const name = user?.fullName || user?.email || "My account";
  const showPhoto = !!user?.hasAvatar && !photoFailed;

  return (
    <AppScreen title="Account" back>
      <AppCard href="/account/profile" className="flex items-center gap-3">
        {showPhoto ? (
          // eslint-disable-next-line @next/next/no-img-element -- the photo comes from the API host with the session cookie
          <img src={profilePhotoUrl(user?.avatarUpdatedAt)} alt="" onError={() => setPhotoFailed(true)} className="h-14 w-14 rounded-full object-cover" />
        ) : (
          <span className="flex h-14 w-14 items-center justify-center rounded-full bg-primary-50 text-lg font-bold text-primary-700 dark:bg-primary-500/20 dark:text-primary-100">
            {initials(name)}
          </span>
        )}
        <span className="min-w-0 flex-1">
          <span className="block truncate text-base font-bold text-primary-700 dark:text-white">{name}</span>
          {user?.email && user.fullName && <span className="block truncate text-xs text-slate-500 dark:text-slate-400">{user.email}</span>}
          <span className="mt-1 block">
            {identityVerified ? <Chip>Identity verified</Chip> : <Chip tone="warning" icon={false}>Identity not verified</Chip>}
          </span>
        </span>
      </AppCard>

      <SectionTitle>Using Zoiko Rooms as</SectionTitle>
      <div role="radiogroup" aria-label="Using Zoiko Rooms as" className="grid grid-cols-2 gap-2 rounded-2xl bg-slate-100 p-1 dark:bg-white/10">
        {(
          [
            { key: "renter", label: "Renter / Tenant" },
            { key: "lister", label: "Landlord / Agent" },
          ] as const
        ).map((o) => (
          <button
            key={o.key}
            type="button"
            role="radio"
            aria-checked={mode === o.key}
            onClick={() => switchTo(o.key)}
            className={cn(
              "rounded-xl px-3 py-2.5 text-sm font-semibold transition-colors",
              mode === o.key ? "bg-white text-primary-700 shadow-sm dark:bg-slate-800 dark:text-white" : "text-slate-500 dark:text-slate-400",
            )}
          >
            {o.label}
          </button>
        ))}
      </div>

      <SectionTitle>Appearance</SectionTitle>
      <ThemePicker />
      <p className="mt-1.5 px-1 text-xs text-slate-500 dark:text-slate-400">System follows your phone&apos;s light or dark setting.</p>

      <SectionTitle>Account</SectionTitle>
      <AppCard className="py-1">
        <Divided>
          <ListRow icon={<UserRound />} title="Profile" subtitle="Name, phone and photo" href="/account/profile" />
          <ListRow icon={<ShieldCheck />} title="Identity verification" subtitle={identityVerified ? "Verified" : "Verify to apply or list"} href="/account/identity" tone="success" />
          {mode === "lister" ? (
            <ListRow icon={<CreditCard />} title="Payments" subtitle="Rent received and listing fees" href="/account/host/payments" />
          ) : (
            <ListRow icon={<Receipt />} title="Rent & deposit payments" subtitle="Your payment records" href="/account/rent-payments" />
          )}
          <ListRow icon={<Settings />} title="Settings" subtitle="Password, notifications, privacy" href="/account/settings" />
        </Divided>
      </AppCard>

      <SectionTitle>Help</SectionTitle>
      <AppCard className="py-1">
        <Divided>
          <ListRow icon={<HelpCircle />} title="Help & support" subtitle="Real people, ready to help" href="/account/support" tone="accent" />
          {LEGAL.map((l) => (
            <a key={l.href} href={l.href} target="_blank" rel="noopener noreferrer" className="block">
              <ListRow icon={l.label.startsWith("Privacy") ? <Lock /> : <FileText />} title={l.label} tone="neutral" />
            </a>
          ))}
        </Divided>
      </AppCard>

      <button
        type="button"
        onClick={signOut}
        disabled={signingOut}
        className="mt-5 flex w-full items-center justify-center gap-2 rounded-xl border border-slate-200 py-3 text-sm font-semibold text-accent-600 hover:bg-accent-50 disabled:opacity-50 dark:border-white/10 dark:hover:bg-accent-500/10"
      >
        <LogOut className="h-4 w-4" />
        {signingOut ? "Signing out…" : "Sign out"}
      </button>
    </AppScreen>
  );
}
