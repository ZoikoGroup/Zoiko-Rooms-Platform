import { ApiError } from "@/lib/api-client";

/**
 * The provider opens the one-time introduction link from Zoiko Rooms' email
 * (ZR-SEARCH-003 SS8). No account is needed: the token plus the provider
 * reference in the link is the authority. Redeeming uses the token up.
 */

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** The renter's shareable fields, in the order they are shown. */
export const INTRODUCTION_FIELD_LABELS: Record<string, string> = {
  name: "Name",
  email: "Email",
  phone: "Phone",
  message: "Message",
};

export async function redeemIntroduction(
  token: string,
  providerRef: string,
  signal?: AbortSignal,
): Promise<Record<string, string>> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/public/external-release/redeem`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, provider_ref: providerRef }),
      signal,
    });
  } catch {
    throw new ApiError(0, "Server disconnected. Please try again in a moment.");
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: unknown };
    throw new ApiError(res.status, typeof body.detail === "string" ? body.detail : "This introduction link is not valid.");
  }
  const data = (await res.json()) as { fields?: Record<string, string> };
  return data.fields ?? {};
}
