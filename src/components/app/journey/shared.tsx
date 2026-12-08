"use client";

import { Home } from "lucide-react";
import { AppScreen } from "@/components/app/ui";
import { resolveImageUrl } from "@/lib/utils";

/**
 * Shows an existing website page inside app view, under an app header. Used for the
 * steps the design doesn't cover (offers, counter-offers, recording a payment...),
 * reached with ?full=1, so nothing the website can do is lost in the app.
 */
export function FullPage({ title, back, children }: { title: string; back: string; children: React.ReactNode }) {
  // The website page brings its own heading ("My Applications"), so the app header is
  // just the back arrow; the title names the region for screen readers.
  return (
    <AppScreen back={back}>
      <section aria-label={title} className="-mx-4 min-w-0 overflow-x-hidden px-4">
        {children}
      </section>
    </AppScreen>
  );
}

/** Room photo, name, area and price: the summary card at the top of Apply / Sublet screens. */
export function RoomSummary({
  name,
  place,
  price,
  image,
}: {
  name: string;
  place?: string;
  price?: string;
  image?: string | null;
}) {
  const src = image ? resolveImageUrl(image) : null;
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white p-3 dark:border-white/10 dark:bg-slate-900">
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt="" className="h-16 w-20 shrink-0 rounded-xl object-cover" />
      ) : (
        <span className="flex h-16 w-20 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-slate-400 dark:bg-white/10">
          <Home className="h-6 w-6" />
        </span>
      )}
      <div className="min-w-0">
        <div className="truncate text-sm font-bold text-slate-800 dark:text-white">{name}</div>
        {place && <div className="truncate text-xs text-slate-500 dark:text-slate-400">{place}</div>}
        {price && <div className="mt-1 text-sm font-semibold text-primary-700 dark:text-primary-200">{price}</div>}
      </div>
    </div>
  );
}

/** Label + input wrapper in the app's style. */
export function AppField({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-xs font-semibold text-slate-700 dark:text-slate-200">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-slate-500 dark:text-slate-400">{hint}</span>}
    </label>
  );
}

export const appInput =
  "w-full rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm text-slate-800 outline-none placeholder:text-slate-400 focus:border-primary-500 focus:ring-2 focus:ring-primary-100 dark:border-white/15 dark:bg-slate-900 dark:text-slate-100 dark:focus:ring-primary-500/30";

export function AppCheck({ checked, onChange, children }: { checked: boolean; onChange: (v: boolean) => void; children: React.ReactNode }) {
  return (
    <label className="flex items-start gap-3 py-2 text-sm text-slate-700 dark:text-slate-200">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 h-5 w-5 shrink-0 rounded border-slate-300 accent-primary-700"
      />
      <span>{children}</span>
    </label>
  );
}

export function ErrorText({ children }: { children: React.ReactNode }) {
  if (!children) return null;
  return (
    <p role="alert" className="rounded-xl bg-accent-50 px-3 py-2 text-xs font-medium text-accent-700 dark:bg-accent-500/15 dark:text-accent-200">
      {children}
    </p>
  );
}
