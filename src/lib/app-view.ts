"use client";

import { useSyncExternalStore } from "react";

/**
 * "App view": the client's mobile-app design (the 18 screens), shown inside the
 * Zoiko Rooms Android app and on phones. The desktop website keeps its own layout.
 *
 * The Android app adds `ZoikoRoomsAndroid/<version>` to its user agent; it draws its
 * own native bottom tab bar, so the website only draws one on phones in a browser.
 */
export const ANDROID_APP_UA = "ZoikoRoomsAndroid";
export const APP_VIEW_MAX_WIDTH = 767;

export function isAndroidAppUserAgent(ua: string | null | undefined): boolean {
  return !!ua && ua.includes(ANDROID_APP_UA);
}

export interface AppViewState {
  /** Show the app design (Android app, or a phone-width browser). */
  appView: boolean;
  /** Inside the Android app (it draws the tab bar natively). */
  inAndroidApp: boolean;
  /** False on the server and the first client pass, before the real value is known. */
  hydrated: boolean;
}

const SERVER: AppViewState = { appView: false, inAndroidApp: false, hydrated: false };
let cached: AppViewState = { ...SERVER, hydrated: true };

function read(): AppViewState {
  if (typeof window === "undefined") return SERVER;
  const inAndroidApp = isAndroidAppUserAgent(navigator.userAgent);
  // matchMedia is missing in some test environments and very old WebViews: treat as wide.
  const narrow = typeof window.matchMedia === "function" && window.matchMedia(`(max-width: ${APP_VIEW_MAX_WIDTH}px)`).matches;
  const appView = inAndroidApp || narrow;
  if (cached.appView !== appView || cached.inAndroidApp !== inAndroidApp) cached = { appView, inAndroidApp, hydrated: true };
  return cached;
}

function subscribe(onChange: () => void) {
  if (typeof window.matchMedia !== "function") return () => undefined;
  const mq = window.matchMedia(`(max-width: ${APP_VIEW_MAX_WIDTH}px)`);
  const update = () => {
    // Keep <html data-appview> (set before first paint) in step when the window resizes.
    document.documentElement.toggleAttribute("data-appview", read().appView);
    onChange();
  };
  mq.addEventListener("change", update);
  return () => mq.removeEventListener("change", update);
}

/** Server render and first hydration pass get `appView: false`, then the real value. */
export function useAppView(): AppViewState {
  return useSyncExternalStore(subscribe, read, () => SERVER);
}

// ------------------------------------------------------------------ bottom tabs

export type AppTabMode = "renter" | "lister";

export interface AppTab {
  key: string;
  label: string;
  href: string;
}

/** Same tabs and order as the native tab bar in the Android app (TabBar.java). */
export const RENTER_TABS: AppTab[] = [
  { key: "home", label: "Home", href: "/account" },
  { key: "search", label: "Search", href: "/account/rent" },
  { key: "saved", label: "Saved", href: "/account/saved" },
  { key: "messages", label: "Messages", href: "/account/messages" },
  { key: "account", label: "Account", href: "/account/menu" },
];

export const LISTER_TABS: AppTab[] = [
  { key: "dashboard", label: "Dashboard", href: "/account/host" },
  { key: "listings", label: "Listings", href: "/account/host/listings" },
  { key: "messages", label: "Messages", href: "/account/messages" },
  { key: "activity", label: "Activity", href: "/account/host/activity" },
  { key: "account", label: "Account", href: "/account/menu" },
];

/** Pages shared by both workspaces: they keep whichever tab set was showing. */
const SHARED_PREFIXES = ["/account/messages", "/account/menu", "/account/settings", "/account/profile", "/account/support", "/account/identity"];

function under(path: string, prefix: string) {
  return path === prefix || path.startsWith(prefix + "/");
}

/** The tab set for a page, or null when the page keeps the current one. */
export function tabModeForPath(path: string): AppTabMode | null {
  if (under(path, "/account/host")) return "lister";
  if (SHARED_PREFIXES.some((p) => under(path, p))) return null;
  return "renter";
}

/** Key of the tab to highlight on this page, or null. */
export function selectedTabKey(path: string, mode: AppTabMode): string | null {
  const tabs = mode === "lister" ? LISTER_TABS : RENTER_TABS;
  if (path === "/account" || path === "/account/host") return tabs[0].key;
  if (under(path, "/find-a-room") || under(path, "/listings")) return "search";
  let best: AppTab | null = null;
  for (const t of tabs) {
    if (t.href === "/account" || t.href === "/account/host") continue;
    if (under(path, t.href) && (!best || t.href.length > best.href.length)) best = t;
  }
  if (best) return best.key;
  if (["/account/settings", "/account/profile", "/account/support", "/account/identity"].some((p) => under(path, p))) return "account";
  return null;
}

const MODE_KEY = "zr_app_tab_mode";

export function readTabMode(): AppTabMode {
  try {
    return localStorage.getItem(MODE_KEY) === "lister" ? "lister" : "renter";
  } catch {
    return "renter";
  }
}

export function writeTabMode(mode: AppTabMode) {
  try {
    localStorage.setItem(MODE_KEY, mode);
  } catch {
    /* private mode: the default set is fine */
  }
}

// --------------------------------------------------------------- first-run flow

const ONBOARDED_KEY = "zr_app_onboarded";
const ROLE_KEY = "zr_app_role";

export function hasSeenWelcome(): boolean {
  try {
    return localStorage.getItem(ONBOARDED_KEY) === "1";
  } catch {
    return true;
  }
}

export function markWelcomeSeen() {
  try {
    localStorage.setItem(ONBOARDED_KEY, "1");
  } catch {
    /* ignore */
  }
}

/** The role picked on the "How will you use Zoiko Rooms?" screen. */
export function readChosenRole(): AppTabMode | null {
  try {
    const v = localStorage.getItem(ROLE_KEY);
    return v === "lister" || v === "renter" ? v : null;
  } catch {
    return null;
  }
}

export function writeChosenRole(role: AppTabMode) {
  try {
    localStorage.setItem(ROLE_KEY, role);
  } catch {
    /* ignore */
  }
  writeTabMode(role);
}
