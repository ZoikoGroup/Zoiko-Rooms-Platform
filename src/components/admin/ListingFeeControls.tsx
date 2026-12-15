"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/Button";
import { ApiError, apiClientFetch } from "@/lib/api-client";

type RefundRequest = { id: number; paymentId: number; reason: string; status: string };
type Promotion = {
  id: number;
  code: string;
  jurisdictionCode: string;
  percentOff: number | null;
  amountOffMinor: number | null;
  maxRedemptions: number | null;
  endsOn: string | null;
  isActive: boolean;
};
type Waiver = { id: number; listingId: string; reason: string; revokedAt: string | null };
type Finding = { paymentId: number; listingId: string; issue: string };

const BASE = "/api/finance/listing-fees";
const INPUT =
  "rounded-xl bg-slate-50 px-3 py-2 text-sm outline-none ring-1 ring-slate-200 focus:ring-2 focus:ring-primary-400 dark:bg-slate-800 dark:text-slate-100 dark:ring-slate-700";
const ROW = "flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 p-3 text-sm dark:bg-slate-800";
const HEADING = "mt-5 text-sm font-semibold text-primary-900 dark:text-white";

const emptyCode = { code: "", jurisdictionCode: "", percentOff: "", amountOff: "", maxRedemptions: "", endsOn: "" };

/** Refund requests, discount codes, waivers and reconciliation for the Listing Fee. */
export function ListingFeeControls({ showToast }: { showToast: (message: string) => void }) {
  const [requests, setRequests] = useState<RefundRequest[]>([]);
  const [promotions, setPromotions] = useState<Promotion[]>([]);
  const [waivers, setWaivers] = useState<Waiver[]>([]);
  const [findings, setFindings] = useState<Finding[] | null>(null);
  const [form, setForm] = useState(emptyCode);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [r, p, w] = await Promise.all([
        apiClientFetch<RefundRequest[]>(`${BASE}/refund-requests`),
        apiClientFetch<Promotion[]>(`${BASE}/promotions`),
        apiClientFetch<Waiver[]>(`${BASE}/waivers`),
      ]);
      setRequests(r);
      setPromotions(p);
      setWaivers(w);
    } catch {
      showToast("Failed to load Listing Fee controls");
    }
  }, [showToast]);

  useEffect(() => {
    load();
  }, [load]);

  async function post(path: string, body?: object) {
    setBusy(true);
    try {
      await apiClientFetch(`${BASE}${path}`, { method: "POST", ...(body ? { body: JSON.stringify(body) } : {}) });
      await load();
      return true;
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : "That didn't work");
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function createCode(e: React.FormEvent) {
    e.preventDefault();
    const created = await post("/promotions", {
      code: form.code.trim(),
      jurisdictionCode: form.jurisdictionCode.trim(),
      percentOff: form.percentOff ? Number(form.percentOff) : null,
      amountOffMinor: form.amountOff ? Math.round(Number(form.amountOff) * 100) : null,
      maxRedemptions: form.maxRedemptions ? Number(form.maxRedemptions) : null,
      endsOn: form.endsOn || null,
    });
    if (created) setForm(emptyCode);
  }

  async function reconcile() {
    setBusy(true);
    try {
      setFindings(await apiClientFetch<Finding[]>(`${BASE}/reconciliation`));
    } catch {
      showToast("Reconciliation could not run");
    } finally {
      setBusy(false);
    }
  }

  const field = (key: keyof typeof emptyCode, label: string, extra: object = {}) => (
    <input
      aria-label={label}
      placeholder={label}
      value={form[key]}
      onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))}
      className={`${INPUT} w-36`}
      {...extra}
    />
  );

  const open = requests.filter((r) => r.status === "OPEN");

  return (
    <section className="rounded-2xl bg-white p-5 shadow-sm ring-1 ring-slate-100 dark:bg-slate-900 dark:ring-white/10">
      <h2 className="font-heading text-base font-bold text-primary-900 dark:text-white">Listing Fee controls</h2>

      <h3 className={HEADING}>Refund requests from hosts</h3>
      <div className="mt-2 space-y-2">
        {open.map((r) => (
          <div key={r.id} className={ROW}>
            <span>
              Payment #{r.paymentId}: {r.reason}
            </span>
            <span className="flex gap-2">
              <Button size="sm" loading={busy} onClick={() => post(`/refund-requests/${r.id}/decide`, { approve: true })}>
                Refund
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={() => post(`/refund-requests/${r.id}/decide`, { approve: false })}
              >
                Decline
              </Button>
            </span>
          </div>
        ))}
        {open.length === 0 && <p className="text-sm text-slate-400">No open requests.</p>}
      </div>

      <h3 className={HEADING}>Discount codes</h3>
      <form className="mt-2 flex flex-wrap gap-2" onSubmit={createCode}>
        {field("code", "Code", { required: true, minLength: 3 })}
        {field("jurisdictionCode", "Market", { required: true })}
        {field("percentOff", "Percent off", { type: "number", min: 1, max: 99 })}
        {field("amountOff", "or amount off", { type: "number", min: 0.01, step: "0.01" })}
        {field("maxRedemptions", "Max uses", { type: "number", min: 1 })}
        {field("endsOn", "Ends on", { type: "date" })}
        <Button type="submit" size="sm" variant="outline" loading={busy}>
          Add code
        </Button>
      </form>
      <div className="mt-2 space-y-2">
        {promotions.map((p) => (
          <div key={p.id} className={ROW}>
            <span>
              {p.code} · {p.jurisdictionCode} · {p.percentOff ? `${p.percentOff}%` : ((p.amountOffMinor ?? 0) / 100).toFixed(2)} off
              {p.maxRedemptions ? ` · max ${p.maxRedemptions}` : ""}
              {p.endsOn ? ` · ends ${p.endsOn}` : ""}
              {p.isActive ? "" : " · off"}
            </span>
            {p.isActive && (
              <Button size="sm" variant="ghost" onClick={() => post(`/promotions/${p.id}/deactivate`)}>
                Turn off
              </Button>
            )}
          </div>
        ))}
      </div>

      <h3 className={HEADING}>Fee waivers</h3>
      <div className="mt-2 space-y-2">
        {waivers.map((w) => (
          <div key={w.id} className={ROW}>
            <span>
              {w.listingId}: {w.reason}
              {w.revokedAt ? " · cancelled" : ""}
            </span>
            {!w.revokedAt && (
              <Button size="sm" variant="ghost" onClick={() => post(`/waivers/${w.id}/revoke`)}>
                Cancel waiver
              </Button>
            )}
          </div>
        ))}
        {waivers.length === 0 && <p className="text-sm text-slate-400">No waivers.</p>}
      </div>

      <h3 className={HEADING}>Reconciliation</h3>
      <Button size="sm" variant="outline" loading={busy} onClick={reconcile}>
        Compare with Stripe now
      </Button>
      {findings && (
        <ul className="mt-2 space-y-2">
          {findings.map((f) => (
            <li key={`${f.paymentId}-${f.issue}`} className={ROW}>
              Payment #{f.paymentId} · {f.listingId}: {f.issue}
            </li>
          ))}
          {findings.length === 0 && <li className="text-sm text-slate-400">Everything matches.</li>}
        </ul>
      )}
    </section>
  );
}
