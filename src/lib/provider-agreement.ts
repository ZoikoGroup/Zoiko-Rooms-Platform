import { ApiError } from "@/lib/api-client";

/**
 * The provider reads and signs the Referral Services Agreement from the personal
 * link in Zoiko Rooms' email (ZR-PARTNER-001). No account is needed: the link
 * proves control of the contact it was sent to. The text shown is an immutable
 * snapshot and its hash is sent back with the signature, so what was signed is
 * exactly what was read.
 */

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const BASE = `${API_URL}/api/public/external-release/agreement`;

export interface AgreementView {
  documentText: string;
  documentHash: string;
  termsVersion: string;
  market: string;
}

async function post<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch {
    throw new ApiError(0, "Server disconnected. Please try again in a moment.");
  }
  if (!res.ok) {
    const data = (await res.json().catch(() => ({}))) as { detail?: unknown };
    throw new ApiError(res.status, typeof data.detail === "string" ? data.detail : "This signing link is not valid.");
  }
  return res.json() as Promise<T>;
}

export async function viewAgreement(token: string, signal?: AbortSignal): Promise<AgreementView> {
  const raw = await post<{ document_text: string; document_hash: string; terms_version: string; market: string }>(
    "/view",
    { token },
    signal,
  );
  return { documentText: raw.document_text, documentHash: raw.document_hash, termsVersion: raw.terms_version, market: raw.market };
}

export async function signAgreement(
  token: string,
  input: { typedName: string; accepted: boolean; documentHash: string },
): Promise<void> {
  await post("/sign", {
    token,
    typed_name: input.typedName,
    accepted: input.accepted,
    document_hash: input.documentHash,
  });
}

export async function declineAgreement(token: string): Promise<void> {
  await post("/decline", { token });
}
