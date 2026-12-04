"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Info, Receipt, Upload } from "lucide-react";
import { ApiError } from "@/lib/api-client";
import { AppButton, AppEmpty, AppError, AppLoading, AppScreen, Chip, Divided, Notice } from "@/components/app/ui";
import { ErrorText } from "@/components/app/journey/shared";
import { EVIDENCE_ACCEPT, EVIDENCE_MAX_MB } from "@/components/user/payment-methods/PaymentMethodFields";
import { latestOwnRecord, monthLabel, paymentChip } from "@/lib/app/journey-api";
import type { RentalPaymentObligation } from "@/lib/types";
import { errorMessage, getOccupancy, listMyRentalPaymentObligations, listRentalPaymentEvidence, uploadRentalPaymentEvidence } from "@/lib/user-api";
import { formatCurrency, formatDate } from "@/lib/utils";

const EVIDENCE_TYPES = ["application/pdf", "image/jpeg", "image/png"];

/**
 * Screen 12 "Payment records". Zoiko Rooms doesn't take rent: renters record what they
 * paid and attach a receipt. "Upload receipt" adds a receipt to the payment you already
 * recorded; recording a new payment opens the website's full payment form (?full=1),
 * which has all the payment-method rules.
 */
export function PaymentRecordsScreen({ occupancyId }: { occupancyId?: number }) {
  const [items, setItems] = useState<RentalPaymentObligation[]>([]);
  const [receipts, setReceipts] = useState<Record<number, number>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [uploadFor, setUploadFor] = useState<RentalPaymentObligation | null>(null);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState("");
  const [uploadError, setUploadError] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      // One rental: its recurring rent is filed under the tenancy, but the first month's
      // rent and the deposit are filed under its agreement, so load both and merge.
      let raw: RentalPaymentObligation[];
      if (occupancyId) {
        const occ = await getOccupancy(occupancyId).catch(() => null);
        const [byOcc, byAgreement] = await Promise.all([
          listMyRentalPaymentObligations(undefined, { limit: 100, offset: 0, occupancyId }),
          occ?.agreementId ? listMyRentalPaymentObligations(undefined, { limit: 100, offset: 0, agreementId: occ.agreementId }) : null,
        ]);
        const byId = new Map<number, RentalPaymentObligation>();
        for (const o of [...byOcc.items, ...(byAgreement?.items ?? [])]) byId.set(o.id, o);
        raw = [...byId.values()];
      } else {
        raw = (await listMyRentalPaymentObligations(undefined, { limit: 100, offset: 0 })).items;
      }
      const list = [...raw].sort((a, b) => b.dueDate.localeCompare(a.dueDate));
      setItems(list);
      // Receipt counts for each payment's latest own record (a handful of small calls).
      const counts: Record<number, number> = {};
      await Promise.all(
        list.slice(0, 24).map(async (o) => {
          const rec = latestOwnRecord(o);
          if (!rec) return;
          const ev = await listRentalPaymentEvidence(rec.id).catch(() => []);
          counts[o.id] = ev.length;
        }),
      );
      setReceipts(counts);
    } catch (err) {
      // An account that has never rented has no guest record yet: that's "no payments", not an error.
      if (err instanceof ApiError && err.status === 403 && /no guest record/i.test(err.message)) {
        setItems([]);
        setReceipts({});
      } else {
        setError(errorMessage(err, "Could not load your payment records."));
      }
    } finally {
      setLoading(false);
    }
  }, [occupancyId]);

  useEffect(() => {
    load();
  }, [load]);

  const fullHref = `/account/rent-payments?full=1${occupancyId ? `&occupancy=${occupancyId}` : ""}`;
  const withRecord = items.filter((o) => latestOwnRecord(o));

  function pickFor(o: RentalPaymentObligation | null) {
    setUploadError("");
    setNotice("");
    const target = o ?? withRecord.find((x) => !receipts[x.id]) ?? withRecord[0] ?? null;
    if (!target) {
      setUploadError("Record a payment first, then add its receipt.");
      return;
    }
    setUploadFor(target);
    fileRef.current?.click();
  }

  async function onFile(file: File | undefined) {
    const target = uploadFor;
    if (fileRef.current) fileRef.current.value = "";
    if (!file || !target) return;
    if (!EVIDENCE_TYPES.includes(file.type)) {
      setUploadError("Receipts can be a PDF, JPG or PNG.");
      return;
    }
    if (file.size > EVIDENCE_MAX_MB * 1024 * 1024) {
      setUploadError(`Receipts can be up to ${EVIDENCE_MAX_MB} MB.`);
      return;
    }
    const rec = latestOwnRecord(target);
    if (!rec) return;
    setUploading(true);
    try {
      await uploadRentalPaymentEvidence(rec.id, file);
      setReceipts((r) => ({ ...r, [target.id]: (r[target.id] ?? 0) + 1 }));
      setNotice(`Receipt added to ${monthLabel(target.dueDate)}.`);
    } catch (err) {
      setUploadError(errorMessage(err, "The receipt didn't upload. Please try again."));
    } finally {
      setUploading(false);
      setUploadFor(null);
    }
  }

  return (
    <AppScreen
      title="Payment records"
      back={occupancyId ? `/account/rentals/${occupancyId}` : true}
      footer={
        !loading && !error && items.length > 0 ? (
          <div className="space-y-2">
            <AppButton tone="outline" onClick={() => pickFor(null)} busy={uploading} disabled={withRecord.length === 0}>
              <Upload className="h-4 w-4" /> Upload receipt
            </AppButton>
            <Link href={fullHref} className="block py-1 text-center text-xs font-semibold text-primary-700 dark:text-primary-200">
              Record a payment or learn more about rental records →
            </Link>
          </div>
        ) : undefined
      }
    >
      <Notice icon={<Info />}>
        Zoiko Rooms connects and stores rental payment records between parties. We do not process your rent: you pay your landlord or
        agent directly.
      </Notice>
      <input ref={fileRef} type="file" accept={EVIDENCE_ACCEPT} className="hidden" onChange={(e) => onFile(e.target.files?.[0])} />
      <div className="mt-3 space-y-2">
        {notice && <Notice tone="success">{notice}</Notice>}
        <ErrorText>{uploadError}</ErrorText>
      </div>

      <div className="mt-2">
        {loading ? (
          <AppLoading />
        ) : error ? (
          <AppError message={error} onRetry={load} />
        ) : items.length === 0 ? (
          <AppEmpty icon={<Receipt />} title="No payment records yet" text="Rent and deposit records appear here once your agreement is signed." />
        ) : (
          <Divided>
            {items.map((o) => {
              const c = paymentChip(o);
              const rec = latestOwnRecord(o);
              const count = receipts[o.id] ?? 0;
              return (
                <div key={o.id} className="py-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="text-sm font-bold text-slate-800 dark:text-white">{monthLabel(o.dueDate)}</div>
                      <div className="truncate text-xs text-slate-500 dark:text-slate-400">
                        {o.displayLabel || "Rent"} · {formatDate(o.dueDate)}
                        {o.listingName ? ` · ${o.listingName}` : ""}
                      </div>
                    </div>
                    <div className="shrink-0 text-right">
                      <div className="text-sm font-bold text-slate-800 dark:text-white">{formatCurrency(o.amount, o.currency)}</div>
                      <Chip tone={c.tone} icon={c.tone === "success"}>
                        {c.label}
                      </Chip>
                    </div>
                  </div>
                  <div className="mt-1 flex items-center justify-between text-xs">
                    <span className="text-slate-500 dark:text-slate-400">
                      {rec ? (count > 0 ? `Receipt uploaded${count > 1 ? ` (${count})` : ""}` : "No receipt yet") : "Not recorded yet"}
                    </span>
                    {rec ? (
                      <button type="button" onClick={() => pickFor(o)} className="font-semibold text-primary-700 dark:text-primary-200">
                        {count > 0 ? "Add another" : "Upload receipt"}
                      </button>
                    ) : (
                      ["DUE", "OVERDUE", "UPCOMING", "PARTIALLY_PAID"].includes(o.status) && (
                        <Link href={fullHref} className="font-semibold text-primary-700 dark:text-primary-200">
                          Record payment
                        </Link>
                      )
                    )}
                  </div>
                </div>
              );
            })}
          </Divided>
        )}
      </div>
    </AppScreen>
  );
}
