"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, ImageOff, Pause, Play, Send } from "lucide-react";
import { AppButton, AppCard, AppError, AppLoading, AppScreen, Chip, Notice, SectionTitle, StepList, formatMoney } from "@/components/app/ui";
import { Toast, useToast } from "@/components/user/ui";
import type { HostedListing, PublishEligibility } from "@/lib/types";
import { listingStatus, listingSteps, monthlyRent, type ListingStep } from "@/lib/app/lister-logic";
import {
  errorMessage,
  getHostedListingPublishEligibility,
  listHostedListings,
  pauseHostedListing,
  resumeHostedListing,
  submitHostedListingForReview,
} from "@/lib/user-api";
import { resolveImageUrl } from "@/lib/utils";

/** Where each "List a room" step is edited on the website. */
function stepHref(key: ListingStep["key"], listingId: string): string {
  switch (key) {
    case "documents":
      return "/account/host/verification";
    case "publish":
      return `/account/host/listings/${encodeURIComponent(listingId)}/fee`;
    default:
      // Property, room, pricing, house rules and legal details are all edited in the
      // website's listing editor (same form, same rules).
      return "/account/host/listings/manage";
  }
}

/** One listing in the app: photo, status, the 7 steps and the next action. */
export function ListingOverview({ listingId }: { listingId: string }) {
  const { toast, showToast } = useToast();
  const [listing, setListing] = useState<HostedListing | null>(null);
  const [eligibility, setEligibility] = useState<PublishEligibility | null>(null);
  const [error, setError] = useState("");
  const [notFound, setNotFound] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const all = await listHostedListings();
      const found = all.find((l) => l.id === listingId) ?? null;
      setListing(found);
      setNotFound(!found);
      setError("");
      if (found && !["PUBLISHED", "ARCHIVED"].includes(found.state)) {
        getHostedListingPublishEligibility(found.id)
          .then(setEligibility)
          .catch(() => setEligibility(null));
      }
    } catch (err) {
      setError(errorMessage(err, "Couldn't load this listing."));
    }
  }, [listingId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function act(run: () => Promise<HostedListing>, done: (l: HostedListing) => string) {
    setBusy(true);
    try {
      const updated = await run();
      showToast(done(updated));
      await load();
    } catch (err) {
      showToast(errorMessage(err, "That didn't work. Please try again."), "error");
    } finally {
      setBusy(false);
    }
  }

  if (error) {
    return (
      <AppScreen title="Listing" back="/account/host/listings">
        <AppError message={error} onRetry={() => void load()} />
      </AppScreen>
    );
  }
  if (notFound) {
    return (
      <AppScreen title="Listing" back="/account/host/listings">
        <AppError message="This listing isn't in your account." />
      </AppScreen>
    );
  }
  if (!listing) {
    return (
      <AppScreen title="Listing" back="/account/host/listings">
        <AppLoading />
      </AppScreen>
    );
  }

  const status = listingStatus(listing.state);
  const steps = listingSteps(listing, eligibility);
  const photo = resolveImageUrl(listing.images?.[0]);
  const canSubmit = ["DRAFT", "EVIDENCE_PENDING", "REJECTED"].includes(listing.state);

  let footer: React.ReactNode = null;
  if (listing.state === "APPROVED") {
    footer = <AppButton href={`/account/host/listings/${encodeURIComponent(listing.id)}/fee`}>Pay listing fee to publish</AppButton>;
  } else if (canSubmit) {
    footer = (
      <AppButton
        tone="accent"
        busy={busy}
        onClick={() =>
          act(
            () => submitHostedListingForReview(listing.id),
            (u) => (u.state === "APPROVED" ? "Approved. Pay the listing fee to go live." : u.state === "PUBLISHED" ? "Your listing is live." : "Submitted."),
          )
        }
      >
        <Send className="h-4 w-4" />
        Continue
      </AppButton>
    );
  } else if (listing.state === "PUBLISHED") {
    footer = (
      <AppButton tone="outline" busy={busy} onClick={() => act(() => pauseHostedListing(listing.id), () => "Listing paused.")}>
        <Pause className="h-4 w-4" />
        Pause listing
      </AppButton>
    );
  } else if (listing.state === "PAUSED") {
    footer = (
      <AppButton busy={busy} onClick={() => act(() => resumeHostedListing(listing.id), () => "Your listing is live again.")}>
        <Play className="h-4 w-4" />
        Resume listing
      </AppButton>
    );
  }

  return (
    <AppScreen title="List a room" subtitle={listing.name || "Untitled room"} back="/account/host/listings" footer={footer}>
      <AppCard className="flex gap-3 p-3">
        <div className="h-16 w-20 shrink-0 overflow-hidden rounded-xl bg-slate-100 dark:bg-white/10">
          {photo ? (
            // eslint-disable-next-line @next/next/no-img-element -- host photos come from several origins
            <img src={photo} alt="" className="h-full w-full object-cover" />
          ) : (
            <div className="flex h-full w-full flex-col items-center justify-center gap-0.5 text-slate-400">
              <ImageOff className="h-5 w-5" />
              <span className="text-[10px]">No photos</span>
            </div>
          )}
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-semibold text-slate-800 dark:text-white">{[listing.location, listing.city].filter(Boolean).join(", ") || listing.name}</div>
          <div className="text-sm">
            <span className="font-bold text-primary-700 dark:text-white">{formatMoney(monthlyRent(listing), listing.currency || "GBP")}</span>
            <span className="text-xs text-slate-500"> / month</span>
          </div>
          <div className="mt-1">
            <Chip tone={status.tone} icon={status.tone === "success"}>
              {status.label}
            </Chip>
          </div>
        </div>
      </AppCard>

      {listing.rejectionReason && ["REJECTED", "SUSPENDED", "EVIDENCE_PENDING"].includes(listing.state) && (
        <div className="mt-3">
          <Notice tone="warning" icon={<AlertTriangle />} title="Changes needed">
            {listing.rejectionReason}
          </Notice>
        </div>
      )}
      {eligibility && !eligibility.eligible && eligibility.reasons.length > 0 && canSubmit && (
        <div className="mt-3">
          <Notice tone="info" icon={<AlertTriangle />} title="Before it can go live">
            <ul className="list-disc pl-4">
              {eligibility.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          </Notice>
        </div>
      )}

      <SectionTitle>Steps</SectionTitle>
      <AppCard className="py-0">
        <StepList steps={steps.map((s) => ({ title: s.title, subtitle: s.subtitle, state: s.state, href: stepHref(s.key, listing.id) }))} />
      </AppCard>
      <Toast toast={toast} />
    </AppScreen>
  );
}
