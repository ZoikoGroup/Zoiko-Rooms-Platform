"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { FileText, Receipt, Repeat } from "lucide-react";
import {
  AppButton,
  AppEmpty,
  AppError,
  AppLoading,
  AppScreen,
  Chip,
  Divided,
  KeyValues,
  ListRow,
  SegmentTabs,
  SectionTitle,
  Timeline,
} from "@/components/app/ui";
import { OCCUPANCY_CHIP } from "@/components/app/journey/RentalsScreen";
import { buildRentalTimeline, latestOfferTerms, monthLabel, paymentChip } from "@/lib/app/journey-api";
import type { RentalTransactionRecord, UserOccupancy } from "@/lib/types";
import { errorMessage, getOccupancy, getRentalTransactionRecord, tenantAgreementPdfUrl, tenantSubletDecisionRecordUrl } from "@/lib/user-api";
import { formatCurrency, formatDate, todayIsoDate } from "@/lib/utils";

type Tab = "timeline" | "documents" | "payments";

/** Screen 11 "Rental record": one tenancy's connected record, from the website's own transaction-record endpoint. */
export function RentalRecordScreen({ occupancyId }: { occupancyId: number }) {
  const [record, setRecord] = useState<RentalTransactionRecord | null>(null);
  const [occ, setOcc] = useState<UserOccupancy | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("timeline");
  const [today] = useState(() => todayIsoDate());

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [r, o] = await Promise.all([getRentalTransactionRecord(occupancyId), getOccupancy(occupancyId).catch(() => null)]);
      setRecord(r);
      setOcc(o);
    } catch (err) {
      setError(errorMessage(err, "This rental record is unavailable right now."));
    } finally {
      setLoading(false);
    }
  }, [occupancyId]);

  useEffect(() => {
    load();
  }, [load]);

  const timeline = useMemo(() => (record ? buildRentalTimeline(record, today) : []), [record, today]);

  const back = "/account/rentals";
  if (loading) return <AppScreen title="Rental record" back={back}><AppLoading /></AppScreen>;
  if (error || !record) return <AppScreen title="Rental record" back={back}><AppError message={error || "Not found."} onRetry={load} /></AppScreen>;

  const o = record.occupancy;
  const offer = record.application?.offer ?? null;
  const agreement = offer?.agreement ?? null;
  const terms = offer ? latestOfferTerms(offer) : null;
  const currency = terms?.currency ?? occ?.currency ?? "GBP";
  const chip = OCCUPANCY_CHIP[o.status] ?? { label: o.status, tone: "neutral" as const };
  const agreementId = agreement?.id ?? occ?.agreementId ?? null;
  const ownPayments = record.rentalPaymentObligations.filter((p) => !p.tenantGuestId || p.tenantGuestId === o.guestId);
  const decidedSublets = record.subletRequests.filter((s) => ["approved", "rejected", "ended"].includes(s.status));

  return (
    <AppScreen title="Rental record" subtitle="A complete record from application to move-out." back={back}>
      <div className="rounded-2xl border border-slate-200 p-3 dark:border-white/10">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="truncate text-sm font-bold text-slate-800 dark:text-white">{o.listingName || `Room #${o.roomId}`}</div>
            <div className="truncate text-xs text-slate-500 dark:text-slate-400">{[o.propertyAddress, o.propertyCity].filter(Boolean).join(", ")}</div>
          </div>
          <Chip tone={chip.tone} icon={chip.tone === "success"}>
            {chip.label}
          </Chip>
        </div>
      </div>

      <div className="mt-4">
        <SegmentTabs
          tabs={[
            { key: "timeline", label: "Timeline" },
            { key: "documents", label: "Documents" },
            { key: "payments", label: "Payments" },
          ]}
          value={tab}
          onChange={setTab}
        />
      </div>

      {tab === "timeline" && (
        <>
          <div className="mt-4">
            <Timeline
              items={timeline.map((t) => ({
                title: t.title,
                date: t.date ? formatDate(t.date) : t.state === "todo" ? "To be completed" : undefined,
                state: t.state,
                badge: t.current ? <Chip tone="primary" icon={false}>Current</Chip> : undefined,
              }))}
            />
          </div>
          <SectionTitle>Key details</SectionTitle>
          <KeyValues
            rows={[
              { label: "Property", value: o.propertyAddress || o.listingName || "—" },
              { label: "Room", value: o.listingName ? `${o.listingName} (#${o.roomId})` : `#${o.roomId}` },
              { label: "Tenancy length", value: terms ? `${terms.termMonths} months (fixed term)` : "—" },
              { label: "Move-in", value: o.moveInDate ? formatDate(o.moveInDate) : "—" },
              { label: "Monthly rent", value: terms ? formatCurrency(terms.monthlyRent, currency) : occ?.monthlyRent != null ? formatCurrency(occ.monthlyRent, currency) : "—" },
              { label: "Deposit", value: terms ? formatCurrency(terms.depositAmount, currency) : "—" },
            ]}
          />
          <SectionTitle>More</SectionTitle>
          <Divided>
            <ListRow icon={<Receipt />} title="Payment records" subtitle="Rent and deposit records for this rental" href={`/account/rent-payments?occupancy=${o.id}`} />
            {o.status === "ACTIVE" && (
              <ListRow icon={<Repeat />} title="Request to sublet" subtitle="Ask your landlord or agent first" href={`/account/sublets/new?occupancy=${o.id}`} />
            )}
          </Divided>
          <Link href="/account/rentals?full=1" className="mt-4 block text-center text-xs font-semibold text-primary-700 dark:text-primary-200">
            Open the full rentals page (move-out, repairs, deposit, changes)
          </Link>
        </>
      )}

      {tab === "documents" && (
        <div className="mt-4">
          {!agreementId && decidedSublets.length === 0 ? (
            <AppEmpty icon={<FileText />} title="No documents yet" text="Your signed agreement appears here." />
          ) : (
            <Divided>
              {agreementId && (
                <a href={tenantAgreementPdfUrl(agreementId)} download className="block">
                  <ListRow
                    icon={<FileText />}
                    title="Tenancy agreement (PDF)"
                    subtitle={agreement?.signedByRenterAt ? `Signed ${formatDate(agreement.signedByRenterAt)}` : "Download"}
                  />
                </a>
              )}
              {decidedSublets.map((s) => (
                <a key={s.id} href={tenantSubletDecisionRecordUrl(s.id)} target="_blank" rel="noreferrer" className="block">
                  <ListRow icon={<FileText />} title="Sublet decision record" subtitle={s.decidedAt ? formatDate(s.decidedAt) : s.status} />
                </a>
              ))}
            </Divided>
          )}
        </div>
      )}

      {tab === "payments" && (
        <div className="mt-4">
          {ownPayments.length === 0 ? (
            <AppEmpty icon={<Receipt />} title="No payment records yet" />
          ) : (
            <Divided>
              {ownPayments
                .slice()
                .sort((a, b) => b.dueDate.localeCompare(a.dueDate))
                .map((p) => {
                  const c = paymentChip(p);
                  return (
                    <div key={p.id} className="flex items-center justify-between gap-3 py-3">
                      <div>
                        <div className="text-sm font-semibold text-slate-800 dark:text-white">{monthLabel(p.dueDate)}</div>
                        <div className="text-xs text-slate-500 dark:text-slate-400">{p.displayLabel || "Rent"} · due {formatDate(p.dueDate)}</div>
                      </div>
                      <div className="text-right">
                        <div className="text-sm font-bold text-slate-800 dark:text-white">{formatCurrency(p.amount, p.currency)}</div>
                        <Chip tone={c.tone} icon={c.tone === "success"}>
                          {c.label}
                        </Chip>
                      </div>
                    </div>
                  );
                })}
            </Divided>
          )}
          <AppButton tone="outline" className="mt-4" href={`/account/rent-payments?occupancy=${o.id}`}>
            Open payment records
          </AppButton>
        </div>
      )}
    </AppScreen>
  );
}
