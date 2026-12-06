"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, FileText, Info } from "lucide-react";
import { AppButton, AppEmpty, AppError, AppLoading, AppScreen, Chip, KeyValues, Notice, SectionTitle } from "@/components/app/ui";
import { AppCheck, ErrorText } from "@/components/app/journey/shared";
import { RENTER_SIGNABLE_AGREEMENT_STATUSES, agreementLabel, latestOfferTerms } from "@/lib/app/journey-api";
import type { DisclosureRequirement, Offer, UserApplication } from "@/lib/types";
import {
  acknowledgeOwnDisclosure,
  errorMessage,
  getOwnOffer,
  getRentalApplication,
  listOwnAgreementDisclosures,
  signOwnAgreement,
  tenantAgreementPdfUrl,
} from "@/lib/user-api";
import { formatCurrency, formatDate } from "@/lib/utils";

/**
 * Screen 10 "Review agreement" (Agreement & e-Signature). Signing uses the website's
 * own call (signOwnAgreement) and is offered only for the same agreement states as
 * the website (sent, partly signed, amendment pending).
 */
export function AgreementScreen({ applicationId }: { applicationId: number }) {
  const [app, setApp] = useState<UserApplication | null>(null);
  const [offer, setOffer] = useState<Offer | null>(null);
  const [disclosures, setDisclosures] = useState<DisclosureRequirement[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [readIt, setReadIt] = useState(false);
  const [agreeTerms, setAgreeTerms] = useState(false);
  const [ackBusy, setAckBusy] = useState<number | null>(null);
  const [signing, setSigning] = useState(false);
  const [error, setError] = useState("");
  const [signed, setSigned] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const [a, o] = await Promise.all([getRentalApplication(applicationId), getOwnOffer(applicationId)]);
      setApp(a);
      setOffer(o);
      if (o.agreement?.id) setDisclosures(await listOwnAgreementDisclosures(o.agreement.id).catch(() => []));
    } catch (err) {
      setLoadError(errorMessage(err, "This agreement could not be loaded."));
    } finally {
      setLoading(false);
    }
  }, [applicationId]);

  useEffect(() => {
    load();
  }, [load]);

  const back = "/account/applications";
  if (loading) return <AppScreen title="Review agreement" back={back}><AppLoading /></AppScreen>;
  if (loadError || !offer) return <AppScreen title="Review agreement" back={back}><AppError message={loadError || "Agreement not found."} onRetry={load} /></AppScreen>;

  const agreement = offer.agreement;
  if (!agreement) {
    return (
      <AppScreen title="Review agreement" back={back}>
        <AppEmpty icon={<FileText />} title="The agreement isn't ready yet" text="The host is preparing it. We'll let you know when it's ready to sign." />
      </AppScreen>
    );
  }

  const terms = latestOfferTerms(offer);
  const canSign = RENTER_SIGNABLE_AGREEMENT_STATUSES.includes(agreement.status) && !agreement.signedByRenterAt;
  const pendingDisclosures = disclosures.filter((d) => d.required && d.status !== "ACKNOWLEDGED");

  async function acknowledge(d: DisclosureRequirement) {
    if (!agreement) return;
    setAckBusy(d.id);
    setError("");
    try {
      const updated = await acknowledgeOwnDisclosure(agreement.id, d.id);
      setDisclosures((list) => list.map((x) => (x.id === d.id ? updated : x)));
    } catch (err) {
      setError(errorMessage(err, "Could not record your acknowledgement."));
    } finally {
      setAckBusy(null);
    }
  }

  async function sign() {
    if (!agreement) return;
    if (!readIt || !agreeTerms) {
      setError("Tick both boxes to sign.");
      return;
    }
    setSigning(true);
    setError("");
    try {
      await signOwnAgreement(agreement.id);
      setSigned(true);
    } catch (err) {
      setError(errorMessage(err, "Could not sign the agreement."));
    } finally {
      setSigning(false);
    }
  }

  if (signed) {
    return (
      <AppScreen title="Agreement signed" back={back}>
        <AppEmpty
          icon={<CheckCircle2 />}
          title="You've signed"
          text="Next the host signs. Depending on where the property is, stamp duty or registration may still be needed before the agreement takes effect."
          action={<AppButton href={back}>Back to applications</AppButton>}
        />
      </AppScreen>
    );
  }

  return (
    <AppScreen
      title="Review agreement"
      back={back}
      footer={
        canSign ? (
          <div className="space-y-2">
            <AppButton tone="accent" onClick={sign} busy={signing} disabled={!readIt || !agreeTerms}>
              Sign agreement
            </AppButton>
            <a href={tenantAgreementPdfUrl(agreement.id)} download className="block py-1 text-center text-sm font-semibold text-primary-700 underline dark:text-primary-200">
              Download PDF
            </a>
          </div>
        ) : undefined
      }
    >
      <div className="flex items-center gap-3 rounded-2xl border border-slate-200 p-3 dark:border-white/10">
        <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary-50 text-primary-700 dark:bg-primary-500/20 dark:text-primary-200">
          <FileText className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-bold text-slate-800 dark:text-white">Tenancy agreement</div>
          <div className="text-xs text-slate-500 dark:text-slate-400">{agreementLabel(agreement.id, agreement.version)}</div>
        </div>
        {agreement.signedByRenterAt ? <Chip>Signed by you</Chip> : null}
      </div>

      <SectionTitle>Key details</SectionTitle>
      <KeyValues
        rows={[
          { label: "Property", value: app?.listingName || offer.listingId },
          { label: "Tenancy length", value: terms ? `${terms.termMonths} ${terms.termMonths === 1 ? "month" : "months"} (fixed term)` : "—" },
          { label: "Move-in", value: terms?.startDate ? formatDate(terms.startDate) : "—" },
          { label: "Monthly rent", value: terms ? formatCurrency(terms.monthlyRent, terms.currency) : "—" },
          { label: "Deposit", value: terms ? formatCurrency(terms.depositAmount, terms.currency) : "—" },
        ]}
      />

      {disclosures.length > 0 && (
        <>
          <SectionTitle>Required disclosures</SectionTitle>
          <div className="divide-y divide-slate-100 rounded-2xl border border-slate-200 px-3 dark:divide-white/10 dark:border-white/10">
            {disclosures.map((d) => (
              <div key={d.id} className="flex items-center justify-between gap-2 py-2.5 text-sm">
                <span className="text-slate-700 dark:text-slate-200">{d.title || d.disclosureType}</span>
                {d.status === "ACKNOWLEDGED" ? (
                  <Chip>Acknowledged</Chip>
                ) : (
                  <AppButton tone="outline" full={false} className="h-8 px-3 text-xs" busy={ackBusy === d.id} onClick={() => acknowledge(d)}>
                    Acknowledge
                  </AppButton>
                )}
              </div>
            ))}
          </div>
        </>
      )}

      {canSign ? (
        <div className="mt-4">
          <a
            href={tenantAgreementPdfUrl(agreement.id)}
            target="_blank"
            rel="noreferrer"
            className="mb-2 inline-flex items-center gap-1.5 text-sm font-semibold text-primary-700 dark:text-primary-200"
          >
            <FileText className="h-4 w-4" /> Read the full agreement
          </a>
          {pendingDisclosures.length > 0 && (
            <Notice tone="warning" icon={<Info />}>
              Please acknowledge the required disclosures above before signing.
            </Notice>
          )}
          <AppCheck checked={readIt} onChange={setReadIt}>
            I have read and understand this agreement.
          </AppCheck>
          <AppCheck checked={agreeTerms} onChange={setAgreeTerms}>
            I agree to the terms and conditions and to sign electronically.
          </AppCheck>
          <Notice icon={<Info />}>
            After you sign, the host signs. Depending on where the property is, stamp duty or registration may still be required before the
            agreement is effective.
          </Notice>
        </div>
      ) : (
        <div className="mt-4 space-y-3">
          <Notice icon={<Info />}>
            {agreement.signedByRenterAt
              ? `You signed on ${formatDate(agreement.signedByRenterAt)}.`
              : "This agreement can't be signed right now."}{" "}
            Its status: {agreement.status.replace(/_/g, " ").toLowerCase()}.
          </Notice>
          <AppButton tone="outline" href={tenantAgreementPdfUrl(agreement.id)}>
            Download PDF
          </AppButton>
          <Link href="/account/applications?full=1" className="block text-center text-xs font-semibold text-primary-700 dark:text-primary-200">
            Open the full applications page
          </Link>
        </div>
      )}
      <div className="mt-2">
        <ErrorText>{error}</ErrorText>
      </div>
    </AppScreen>
  );
}
