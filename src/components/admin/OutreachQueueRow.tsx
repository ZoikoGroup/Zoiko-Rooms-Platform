"use client";

import { useState } from "react";
import {
  getExternalOutreachDetail,
  sendExternalOutreachInvitation,
  type OutreachDetail,
  type OutreachQueueItem,
} from "@/lib/external-search";

function money(minor: number | null, currency: string | null, period: string | null): string {
  if (minor == null) return "Price not given";
  const amount = (minor / 100).toLocaleString(undefined, { maximumFractionDigits: 0 });
  return `${currency ?? ""} ${amount}${period ? ` / ${period.toLowerCase()}` : ""}`.trim();
}

/** One request in the operator queue: the room, and (on open) the provider's contact and a
 *  "Send invitation" action. Opening a row reads the contact, which the server audits. */
export function OutreachQueueRow({ row, onSent }: { row: OutreachQueueItem; onSent: () => void }) {
  const [detail, setDetail] = useState<OutreachDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [result, setResult] = useState<string | null>(null);

  async function toggle() {
    if (detail) return setDetail(null);
    setBusy(true);
    setError(null);
    try {
      setDetail(await getExternalOutreachDetail(row.outreachId));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    setBusy(true);
    setError(null);
    try {
      const res = await sendExternalOutreachInvitation(row.outreachId, detail?.providerContact ? undefined : email.trim());
      setResult(res.outreachStatus);
      if (res.outreachStatus === "SENT") onSent();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-xl border border-slate-100 bg-white px-3.5 py-3 dark:border-white/5 dark:bg-white/[0.02]">
      <button type="button" onClick={toggle} className="flex w-full items-start justify-between gap-2 text-left">
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-slate-800 dark:text-slate-100">
            {row.roomType ?? "Room"} · {money(row.priceMinor, row.currency, row.pricePeriod)}
          </p>
          <p className="mt-0.5 truncate text-xs text-slate-400">
            {row.approxLocation || "Area hidden"} · asked by {row.requestedByEmail || `User #${row.requestedByUserId}`}
          </p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {row.sourceId} · {row.inventoryScope ?? "UNKNOWN"} · {row.contactAvailable ? "Contact on file" : "No contact on file"}
          </p>
        </div>
        <span className="shrink-0 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-800">
          {result ?? row.outreachStatus}
        </span>
      </button>

      {busy && !detail && <p className="mt-2 text-xs text-slate-400">Loading...</p>}
      {error && <p className="mt-2 text-xs text-red-600">{error}</p>}

      {detail && (
        <div className="mt-3 space-y-1.5 border-t border-slate-100 pt-3 text-xs text-slate-600 dark:border-white/10 dark:text-slate-300">
          <p><b>Provider:</b> {detail.providerName ?? "Not given"}</p>
          <p><b>Contact:</b> {detail.providerContact ?? "None on file"}</p>
          <p><b>Address:</b> {detail.exactAddress ?? "Not given"}</p>
          {detail.sourceUrl && <p className="truncate"><b>Source:</b> {detail.sourceUrl}</p>}
          {!detail.providerContact && (
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="Provider email (found elsewhere)"
              className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs dark:border-white/10 dark:bg-transparent"
            />
          )}
          {row.outreachStatus === "PENDING" && !result && (
            <button
              type="button"
              onClick={send}
              disabled={busy || (!detail.providerContact && !email.trim())}
              className="mt-1 rounded-lg bg-primary-700 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
            >
              {busy ? "Sending..." : "Send invitation"}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
