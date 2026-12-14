import { clsx, type ClassValue } from "clsx";
import { getDisplayPreferences } from "@/lib/display-preferences";

export function cn(...inputs: ClassValue[]) {
  return clsx(inputs);
}

// A locale isn't derivable from a currency code, so each supported currency gets
// a sensible display locale here. Anything not listed falls back to "en-US" --
// this platform is multi-jurisdiction (England/GBP, India/INR, etc.), so there is
// no single "home" currency to assume when one isn't specified.
const CURRENCY_LOCALES: Record<string, string> = {
  INR: "en-IN",
  GBP: "en-GB",
  USD: "en-US",
  EUR: "en-IE",
  CAD: "en-CA",
  AUD: "en-AU",
  AED: "en-AE",
  SGD: "en-SG",
  NZD: "en-NZ",
};

/** `currency` is optional and defaults to "USD" as a neutral international
 *  fallback -- only used when a call site genuinely has no currency to pass
 *  (e.g. a cross-currency aggregate). Prefer always passing the record's own
 *  `currency` field when one exists; this platform is not India-only. */
export function formatCurrency(amount: number, currency: string = "USD") {
  const locale = CURRENCY_LOCALES[currency] ?? "en-US";
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(amount);
}

/** The symbol for a currency ("£", "₹", "$"), or the code itself when the browser knows no symbol. Used where a form
 *  label must name the money a person is typing in, so it follows the property's currency, never a fixed one. */
export function currencySymbol(currency: string): string {
  try {
    const parts = new Intl.NumberFormat(CURRENCY_LOCALES[currency] ?? "en-US", { style: "currency", currency }).formatToParts(0);
    return parts.find((p) => p.type === "currency")?.value ?? currency;
  } catch {
    return currency;
  }
}

/** ZR-PAY-002's own examples show two-decimal amounts (£850.00, £24.99) --
 *  formatCurrency's maximumFractionDigits: 0 would round those away, so this
 *  is a separate helper for the Listing Fee / rental payment screens rather
 *  than changing formatCurrency's existing, widely-relied-on behavior.
 *  Lets Intl.NumberFormat use each currency's own natural decimal places. */
export function formatMoney(amount: number, currency: string) {
  const locale = CURRENCY_LOCALES[currency] ?? "en-GB";
  return new Intl.NumberFormat(locale, { style: "currency", currency }).format(amount);
}

/** A bare "YYYY-MM-DD" is a calendar date, not an instant -- it's shown as-is,
 *  never shifted into another time zone (which could move it a day). */
function isDateOnly(date: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(date);
}

/** Dates and times follow the user's Settings > Preferences (region's date
 *  order, time zone, 12/24-hour clock) -- see lib/display-preferences.ts. */
export function formatDate(date: string) {
  const prefs = getDisplayPreferences();
  return new Date(date).toLocaleDateString(prefs.locale, {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: isDateOnly(date) ? "UTC" : prefs.timeZone,
  });
}

/** ZR-PAY-002 Section 5.1's own timestamp style ("18 Sep 2026, 14:31") --
 *  used wherever a payment declaration/confirmation timestamp, not just a
 *  due date, needs to be shown. */
export function formatDateTime(date: string) {
  const prefs = getDisplayPreferences();
  return new Date(date).toLocaleString(prefs.locale, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: prefs.timeFormat === "12h",
    timeZone: prefs.timeZone,
  });
}

/** Client-side-only preview helper for the shortening/extension request
 * modals -- mirrors the backend's crud/occupancy.py:_add_months calendar-month
 * add closely enough for a "current vs proposed" display; the server remains
 * the source of truth for the actual committed date. */
export function addMonths(isoDate: string, months: number): string {
  const d = new Date(isoDate + "T00:00:00");
  d.setMonth(d.getMonth() + months);
  return d.toISOString().slice(0, 10);
}

/** Today as a "YYYY-MM-DD" string in the browser's local timezone -- matches
 *  what `<input type="date">` both displays and compares against, so this is
 *  the right "today" for a `min` attribute or a client-side past-date check
 *  (as opposed to UTC, which could be a day off from the user's actual today). */
export function todayIsoDate(): string {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Listing/property photo URLs are a mix of genuine external URLs (e.g. the
 *  seeded Unsplash photos) and our own /uploads storage. Only the latter needs
 *  an origin -- and it's always resolved against this app's own
 *  NEXT_PUBLIC_API_URL, never an origin baked into the stored value itself.
 *  That also self-heals any URL saved with a stale/mismatched origin (the
 *  backend's PUBLIC_API_URL is a separate env var that can drift from this
 *  one), without needing to rewrite anything in the database. */
export function resolveImageUrl(url: string | undefined | null): string | undefined {
  if (!url) return url ?? undefined;
  const uploadsPath = url.match(/\/uploads\/[^/?#]+/)?.[0];
  return uploadsPath ? `${API_URL}${uploadsPath}` : url;
}

/** A place name written the same way everywhere: "SIDMOUTH" and "sidmouth" both read "Sidmouth". Words typed in mixed case
 *  ("McDonald", "St Albans") are left alone, and two-letter capitals ("TX", "UK", "US") stay capitals. */
export function formatPlaceName(value: string | null | undefined): string {
  return (value ?? "").replace(/\p{L}+/gu, (word) => {
    const upper = word === word.toUpperCase();
    const lower = word === word.toLowerCase();
    if (!upper && !lower) return word;
    if (upper && word.length <= 2) return word;
    return word.charAt(0).toUpperCase() + word.slice(1).toLowerCase();
  });
}
