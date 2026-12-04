"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, Check } from "lucide-react";
import { AppButton, AppCard, AppError, AppLoading, AppScreen, CheckDot, Notice, formatMoney } from "@/components/app/ui";
import { ListingFeeCheckout, type StripeReturn } from "@/components/user/ListingFeeCheckout";
import type { ListingFeeListingStatus, ListingFeeQuote } from "@/lib/types";
import { createListingFeeQuote, errorMessage, getListingFeeStatus, resolveListingFeeCheckoutSession } from "@/lib/user-api";

const TERMS_URL = "https://zoikorooms.com/legal/terms-of-use";

/**
 * Screen 16: Listing fee / publish. The design's summary (one-time fee from the real
 * quote, what it covers) on top; "Proceed to publish" opens the website's own
 * ListingFeeCheckout below it, which does the billing country, terms, re-quote and
 * Stripe checkout exactly as on the website.
 *
 * Either `listingId` (from a listing), or `checkoutSessionId` (back from Stripe:
 * the backend sends the lister to /account/host/listings?checkoutSessionId=…).
 */
export function ListingFeeScreen({
  listingId: givenListingId,
  checkoutSessionId,
  stripeReturn,
}: {
  listingId?: string;
  checkoutSessionId?: string;
  stripeReturn?: StripeReturn;
}) {
  const router = useRouter();
  const [listingId, setListingId] = useState<string | null>(givenListingId ?? null);
  const [status, setStatus] = useState<ListingFeeListingStatus | null>(null);
  const [quote, setQuote] = useState<ListingFeeQuote | null>(null);
  const [quoteError, setQuoteError] = useState("");
  const [error, setError] = useState("");
  const [proceeding, setProceeding] = useState(Boolean(checkoutSessionId));
  const [attempt, setAttempt] = useState(0);

  // Back from Stripe: find which listing it was for.
  useEffect(() => {
    if (!checkoutSessionId || givenListingId) return;
    let cancelled = false;
    resolveListingFeeCheckoutSession(checkoutSessionId)
      .then((payment) => !cancelled && setListingId(payment.listingId))
      .catch((err) => !cancelled && setError(errorMessage(err, "Could not confirm your Listing Fee payment. Please try again from your listing.")));
    return () => {
      cancelled = true;
    };
  }, [checkoutSessionId, givenListingId]);

  useEffect(() => {
    if (!listingId) return;
    let cancelled = false;
    getListingFeeStatus(listingId)
      .then(async (s) => {
        if (cancelled) return;
        setStatus(s);
        if (s.feePaid) return;
        try {
          const q = await createListingFeeQuote(listingId);
          if (!cancelled) setQuote(q);
        } catch (err) {
          if (!cancelled) setQuoteError(errorMessage(err, "Listing fee currently unavailable in this market."));
        }
      })
      .catch((err) => !cancelled && setError(errorMessage(err, "Could not load the Listing Fee for this listing.")));
    return () => {
      cancelled = true;
    };
  }, [listingId, attempt]);

  const backTo = listingId ? `/account/host/listings/${encodeURIComponent(listingId)}` : "/account/host/listings";

  if (error) {
    return (
      <AppScreen title="Listing fee" back={backTo}>
        <AppError
          message={error}
          onRetry={() => {
            setError("");
            setAttempt((n) => n + 1);
          }}
        />
      </AppScreen>
    );
  }
  if (!status || !listingId) {
    return (
      <AppScreen title="Listing fee" back={backTo}>
        <AppLoading />
      </AppScreen>
    );
  }

  const blocked = status.checkoutBlockers.length > 0;

  return (
    <AppScreen title="Listing fee" back={backTo}>
      {!proceeding && (
        <>
          <AppCard className="mt-2 flex flex-col items-center px-5 py-6 text-center">
            <span className="flex h-14 w-14 items-center justify-center rounded-full bg-emerald-500 text-white">
              <Check className="h-8 w-8" strokeWidth={3} />
            </span>
            {status.feePaid ? (
              <>
                <div className="mt-4 text-[15px] font-bold text-primary-700 dark:text-white">Listing fee paid</div>
                <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{status.listingName}</p>
              </>
            ) : (
              <>
                <div className="mt-4 text-sm font-semibold text-slate-600 dark:text-slate-300">One-time listing fee</div>
                {quoteError && !quote ? (
                  // No price is set for this market yet: say so instead of showing a dash.
                  <div className="mt-2 text-base font-bold text-slate-500 dark:text-slate-400">Price not available yet</div>
                ) : (
                  <div className="mt-1 font-heading text-4xl font-extrabold text-primary-700 dark:text-white">
                    {quote ? formatMoney(quote.totalAmount, quote.currency) : "…"}
                  </div>
                )}
                <div className="mt-1 text-sm text-slate-500 dark:text-slate-400">for this listing</div>
                <div className="mt-0.5 truncate text-xs text-slate-400">{status.listingName}</div>
              </>
            )}
          </AppCard>

          <ul className="mt-4 space-y-2.5 px-1">
            {["No commission on rent", "Covers verification and listing review", "Keeps Zoiko Rooms safe and trusted"].map((t) => (
              <li key={t} className="flex items-center gap-2.5 text-sm text-slate-700 dark:text-slate-200">
                <CheckDot />
                {t}
              </li>
            ))}
          </ul>

          <p className="mt-4 px-1 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
            You keep 100% of your rental income. Zoiko Rooms only charges listers a one-time listing fee.
          </p>

          {quoteError && !status.feePaid && (
            <div className="mt-4">
              <Notice tone="warning" icon={<AlertTriangle />}>
                {quoteError}
              </Notice>
            </div>
          )}
          {blocked && !status.feePaid && (
            <div className="mt-4">
              <Notice tone="warning" icon={<AlertTriangle />} title="Finish these first">
                <ul className="list-disc pl-4">
                  {status.checkoutBlockers.map((b) => (
                    <li key={b}>{b}</li>
                  ))}
                </ul>
              </Notice>
            </div>
          )}

          <div className="mt-6 space-y-3">
            {status.feePaid ? (
              <AppButton href={backTo}>View listing</AppButton>
            ) : (
              <AppButton onClick={() => setProceeding(true)} disabled={!quote || blocked}>
                Proceed to publish
              </AppButton>
            )}
            <a href={TERMS_URL} target="_blank" rel="noreferrer" className="block text-center text-xs font-semibold text-primary-700 dark:text-primary-200">
              View our fee terms →
            </a>
          </div>
        </>
      )}

      {proceeding && (
        <div className="mt-2">
          <ListingFeeCheckout
            listingId={listingId}
            returningCheckoutSessionId={checkoutSessionId}
            stripeReturn={stripeReturn}
            onDone={() => router.replace(backTo)}
          />
        </div>
      )}
    </AppScreen>
  );
}
