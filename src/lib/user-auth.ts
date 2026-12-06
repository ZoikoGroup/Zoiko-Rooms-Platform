import { unregisterPushToken } from "@/lib/app/push";
import { clearDisplayPreferences } from "@/lib/display-preferences";
import { apiClientFetch } from "@/lib/api-client";
import { broadcastSessionChange } from "@/lib/session-guard";
import { UserProfile } from "@/lib/types";

/**
 * USER (renter / host) session helpers.
 *
 * These talk to `/api/users/*`, which the backend authenticates with the
 * `zoiko_user_token` cookie. They are intentionally separate from `@/lib/auth`,
 * which owns the Admin / Super Admin `zoiko_admin_token` session. Both cookies can
 * be present in the same browser at the same time without interfering -- the
 * backend picks the right one by cookie name.
 */

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Where "Continue with Google" sends the browser: the backend starts the sign-in with Google and, after Google sends the
 *  person back, signs them in and returns them to `next` (the visitor's own search or an account page). */
export function googleSignInUrl(next: string | null): string {
  const query = next ? `?next=${encodeURIComponent(next)}` : "";
  return `${API_URL}/api/users/oauth/google/start${query}`;
}

const GOOGLE_ERRORS: Record<string, string> = {
  google_not_configured: "Sign in with Google is not set up yet. Please use your email and password.",
  google_denied: "Google sign-in was cancelled. You can try again or use your email and password.",
  email_not_verified: "Google has not verified that email address, so we could not sign you in with it. Please use your email and password.",
  account_deactivated: "This account has been deactivated.",
  state_missing: "That sign-in link has expired. Please try again.",
  state_expired: "That sign-in link has expired. Please try again.",
  state_mismatch: "That sign-in did not start here, so it was stopped. Please try again.",
  google_unreachable: "We could not reach Google. Please try again in a moment.",
};

/** The plain message for a `?error=` code the backend puts on the login page after a failed Google sign-in. */
export function googleErrorMessage(code: string | null): string {
  if (!code) return "";
  return GOOGLE_ERRORS[code] ?? "We could not sign you in with Google. Please try again or use your email and password.";
}

/** `remember` keeps the person signed in for 30 days instead of 24 hours. */
export async function userLogin(email: string, password: string, remember = false): Promise<UserProfile> {
  const profile = await apiClientFetch<UserProfile>("/api/users/login", {
    method: "POST",
    body: JSON.stringify({ email, password, remember }),
  });
  // The zoiko_user_token cookie is shared by every tab in this browser, not
  // just this one -- tell any other open tab a different account just took it
  // over (see @/lib/session-guard).
  broadcastSessionChange("user", profile.id);
  return profile;
}

export function userRegister(
  fullName: string,
  email: string,
  phone: string,
  password: string
): Promise<{ message: string; userId: number | null }> {
  return apiClientFetch<{ message: string; userId: number | null }>("/api/users/register", {
    method: "POST",
    body: JSON.stringify({ fullName, email, phone, password }),
  });
}

export async function userLogout(): Promise<void> {
  // Android app: stop this phone's push alerts for the account that is signing out.
  await unregisterPushToken();
  await apiClientFetch("/api/users/logout", { method: "POST" });
  clearDisplayPreferences();
  broadcastSessionChange("user", null);
}

export async function getCurrentUser(): Promise<UserProfile | null> {
  try {
    return await apiClientFetch<UserProfile>("/api/users/me");
  } catch {
    return null;
  }
}

export async function updateUserProfile(fullName: string, phone: string): Promise<UserProfile> {
  await apiClientFetch("/api/users/profile", {
    method: "PUT",
    body: JSON.stringify({ fullName, phone }),
  });
  // PUT /profile has no declared response model on the backend, so read the
  // canonical profile back instead of trusting the update's response shape.
  return apiClientFetch<UserProfile>("/api/users/me");
}

export function changeUserPassword(currentPassword: string, newPassword: string): Promise<{ ok: boolean }> {
  return apiClientFetch<{ ok: boolean }>("/api/users/password", {
    method: "PUT",
    body: JSON.stringify({ currentPassword, newPassword }),
  });
}

/** Always resolves with a generic message, whether or not the email matched an
 *  account -- the backend never reveals which, so don't infer anything from this
 *  succeeding vs. throwing (it only throws on a network/server failure). */
export function requestPasswordReset(email: string): Promise<{ message: string }> {
  return apiClientFetch<{ message: string }>("/api/users/forgot-password", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export function resetPassword(token: string, newPassword: string): Promise<{ message: string }> {
  return apiClientFetch<{ message: string }>("/api/users/reset-password", {
    method: "POST",
    body: JSON.stringify({ token, newPassword }),
  });
}
