"use client";

import { apiClientFetch } from "@/lib/api-client";

/**
 * Phone push notifications in the Android app (Firebase Cloud Messaging).
 *
 * The app's native shell (PushBridge.java) exposes window.ZoikoShell on this site only.
 * Signed in, the page asks it for the phone's push token and registers it for this
 * person; signing out removes it, so the next person on the phone never gets the
 * previous person's alerts (Capacitor guide 8.5).
 */

interface ShellChannel {
  postMessage(message: string): void;
  addEventListener(type: "message", listener: (e: { data: string }) => void): void;
  removeEventListener(type: "message", listener: (e: { data: string }) => void): void;
}

const TOKEN_KEY = "zr_push_token";

function shell(): ShellChannel | null {
  if (typeof window === "undefined") return null;
  return ((window as unknown as { ZoikoShell?: ShellChannel }).ZoikoShell) ?? null;
}

function remember(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* private mode: sign-out just can't unregister this phone */
  }
}

/** Ask the app for its push token and register it. Returns a cleanup function. */
export function registerPushWithApp(): () => void {
  const channel = shell();
  if (!channel) return () => undefined;
  const onMessage = (e: { data: string }) => {
    let msg: { type?: string; token?: string; platform?: string };
    try {
      msg = JSON.parse(e.data);
    } catch {
      return;
    }
    if (msg.type !== "pushToken" || !msg.token) return;
    const token = msg.token;
    apiClientFetch<void>("/api/users/push-devices", {
      method: "POST",
      body: JSON.stringify({ token, platform: msg.platform || "android" }),
    })
      .then(() => remember(token))
      .catch(() => undefined);
  };
  channel.addEventListener("message", onMessage);
  channel.postMessage(JSON.stringify({ type: "pushToken" }));
  return () => channel.removeEventListener("message", onMessage);
}

/** Before signing out: stop this phone's alerts for the account that is leaving. */
export async function unregisterPushToken(): Promise<void> {
  let token: string | null = null;
  try {
    token = localStorage.getItem(TOKEN_KEY);
  } catch {
    return;
  }
  if (!token) return;
  try {
    await apiClientFetch<void>("/api/users/push-devices/unregister", { method: "POST", body: JSON.stringify({ token }) });
  } catch {
    /* signed out anyway; the backend also drops tokens that stop working */
  } finally {
    remember(null);
  }
}
