"use client";

import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, ClipboardCheck, ShieldAlert } from "lucide-react";
import { AppButton, AppEmpty, AppError, AppLoading, AppScreen, KeyValues, Notice, StepList, type StepState } from "@/components/app/ui";
import { AppCheck, AppField, ErrorText, RoomSummary, appInput } from "@/components/app/journey/shared";
import { isApplicationOpen } from "@/lib/applications";
import {
  APPLY_STEPS,
  EMPTY_APPLY_FORM,
  buildApplyMessage,
  firstInvalidApplyStep,
  validateApplyStep,
  type ApplyForm,
  type ApplyStepKey,
} from "@/lib/app/journey-api";
import type { PublicListing } from "@/lib/types";
import { mapListingToFindARoomItem } from "@/components/user/RentBrowser";
import { useUserSession } from "@/components/user/UserSessionContext";
import { errorMessage, getPublicListing, listRentalApplications, submitRentalApplication } from "@/lib/user-api";
import { formatCurrency, formatDate, todayIsoDate } from "@/lib/utils";

/**
 * Screen 9 "Apply to rent": room card, five steps, navy Continue. It sends the same
 * application as the website's Apply modal (submitRentalApplication: a message to the
 * host and an optional move-in date). The extra steps are written into that message,
 * clearly labelled, because the application has no separate fields for them.
 */
export function ApplyToRentScreen({ listingId }: { listingId: string }) {
  const { identityVerified, identityStatus, loading: sessionLoading } = useUserSession();
  const [listing, setListing] = useState<PublicListing | null>(null);
  const [alreadyApplied, setAlreadyApplied] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [form, setForm] = useState<ApplyForm>(EMPTY_APPLY_FORM);
  const [open, setOpen] = useState<ApplyStepKey | null>(null);
  const [done, setDone] = useState<Set<ApplyStepKey>>(new Set());
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [today] = useState(() => todayIsoDate());

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const [found, apps] = await Promise.all([getPublicListing(listingId), listRentalApplications().catch(() => [])]);
      setListing(found);
      setAlreadyApplied(apps.some((a) => a.listingId === listingId && isApplicationOpen(a)));
    } catch (err) {
      setLoadError(errorMessage(err, "This room could not be found. It may have been withdrawn or unpublished."));
    } finally {
      setLoading(false);
    }
  }, [listingId]);

  useEffect(() => {
    load();
  }, [load]);

  // A step is one history entry, so Back (the header arrow or Android's back key)
  // returns to the step list instead of leaving the half-filled application.
  useEffect(() => {
    const onPop = () => setOpen(null);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  function openStep(k: ApplyStepKey | null) {
    if (open === null && k !== null) window.history.pushState({ zrApplyStep: k }, "");
    if (open !== null && k === null && window.history.state?.zrApplyStep) {
      window.history.back(); // popstate closes the step
      return;
    }
    setOpen(k);
  }

  const set = <K extends keyof ApplyForm>(key: K, value: ApplyForm[K]) => setForm((f) => ({ ...f, [key]: value }));
  const back = `/account/rent/${encodeURIComponent(listingId)}`;

  if (loading) return <AppScreen title="Apply to rent" back={back}><AppLoading /></AppScreen>;
  if (loadError || !listing) return <AppScreen title="Apply to rent" back={back}><AppError message={loadError || "Room not found."} onRetry={load} /></AppScreen>;

  const summary = (
    <RoomSummary
      name={listing.name}
      place={[listing.location, listing.city].filter(Boolean).join(", ")}
      price={`${formatCurrency(mapListingToFindARoomItem(listing, 0).monthlyRent, listing.currency)} / month`}
      image={listing.images?.[0]}
    />
  );

  if (submitted) {
    return (
      <AppScreen title="Application sent" back="/account/applications">
        {summary}
        <AppEmpty
          icon={<CheckCircle2 />}
          title="Your application is with the host"
          text="You'll get a message when they reply. You can follow it in Applications."
          action={<AppButton href="/account/applications">View my applications</AppButton>}
        />
      </AppScreen>
    );
  }

  if (alreadyApplied) {
    return (
      <AppScreen title="Apply to rent" back={back}>
        {summary}
        <AppEmpty
          icon={<ClipboardCheck />}
          title="You've already applied for this room"
          text="Follow its progress in Applications."
          action={<AppButton href="/account/applications">View my applications</AppButton>}
        />
      </AppScreen>
    );
  }

  const indexOf = (k: ApplyStepKey) => APPLY_STEPS.findIndex((s) => s.key === k);
  const firstOpen = APPLY_STEPS.find((s) => !done.has(s.key))?.key ?? "review";

  function next(from: ApplyStepKey) {
    const problem = validateApplyStep(from, form, today);
    if (problem) {
      setError(problem);
      return;
    }
    setError("");
    setDone((d) => new Set(d).add(from));
    const i = indexOf(from);
    if (i < APPLY_STEPS.length - 1) setOpen(APPLY_STEPS[i + 1].key);
    else openStep(null);
    window.scrollTo({ top: 0 });
  }

  async function submit() {
    if (!listing) return;
    const problem = firstInvalidApplyStep(form, today);
    if (problem) {
      setError(problem.error);
      openStep(problem.step);
      return;
    }
    setError("");
    setSubmitting(true);
    try {
      await submitRentalApplication({ listingId: listing.id, message: buildApplyMessage(form), desiredMoveIn: form.desiredMoveIn || null });
      setSubmitted(true);
    } catch (err) {
      setError(errorMessage(err, "Could not submit your application."));
    } finally {
      setSubmitting(false);
    }
  }

  // The backend only accepts applications from people who verified their identity: say so
  // before they fill in the steps, with the way to do it.
  const identityInReview = identityStatus === "pending";
  const verifyFirst = !sessionLoading && !identityVerified && (
    <Notice tone="warning" icon={<ShieldAlert className="h-5 w-5" />} title={identityInReview ? "Your identity check is in review" : "Verify your identity to apply"}>
      <p>
        {identityInReview
          ? "You can fill in your application now and send it once your identity is approved."
          : "You can fill in your application now, but you need a verified identity before you can send it."}
      </p>
      <AppButton href="/account/identity" full={false} className="mt-2">
        {identityInReview ? "View status" : "Verify identity"}
      </AppButton>
    </Notice>
  );

  // ----------------------------------------------------------- step overview
  if (!open) {
    const steps = APPLY_STEPS.map((s) => ({
      title: s.title,
      state: (done.has(s.key) ? "done" : s.key === firstOpen ? "current" : "todo") as StepState,
      onClick: () => {
        setError("");
        openStep(s.key);
      },
    }));
    return (
      <AppScreen title="Apply to rent" back={back} footer={<AppButton onClick={() => openStep(firstOpen)}>Continue</AppButton>}>
        {summary}
        {verifyFirst && <div className="mt-4">{verifyFirst}</div>}
        <div className="mt-4">
          <StepList steps={steps} />
        </div>
      </AppScreen>
    );
  }

  // ------------------------------------------------------------- one step
  const step = APPLY_STEPS[indexOf(open)];
  const isReview = open === "review";
  return (
    <AppScreen
      title={step.title}
      subtitle={`Step ${indexOf(open) + 1} of ${APPLY_STEPS.length} · ${listing.name}`}
      back
      action={
        <button type="button" onClick={() => openStep(null)} className="text-sm font-semibold text-primary-700 dark:text-white">
          All steps
        </button>
      }
      footer={
        isReview ? (
          <AppButton tone="accent" onClick={submit} busy={submitting}>
            Submit application
          </AppButton>
        ) : (
          <AppButton onClick={() => next(open)}>Continue</AppButton>
        )
      }
    >
      <div className="space-y-4">
        {open === "about" && (
          <>
            <AppField label="Introduce yourself to the host (optional)" hint="Who you are and why you're moving. The host reads this first.">
              <textarea
                rows={5}
                value={form.about}
                onChange={(e) => set("about", e.target.value)}
                placeholder="I'm relocating for work and looking for a 6-month stay…"
                className={appInput}
              />
            </AppField>
            <AppField label="Occupation (optional)">
              <input value={form.occupation} onChange={(e) => set("occupation", e.target.value)} placeholder="e.g. Nurse, student, software engineer" className={appInput} />
            </AppField>
          </>
        )}

        {open === "household" && (
          <>
            <AppField label="How many people will live in the room?">
              <input type="number" inputMode="numeric" min={1} max={20} value={form.occupants} onChange={(e) => set("occupants", e.target.value)} className={appInput} />
            </AppField>
            <AppField label="Anything the host should know (optional)" hint="For example: a partner moving in, pets, or working from home.">
              <textarea rows={3} value={form.household} onChange={(e) => set("household", e.target.value)} className={appInput} />
            </AppField>
          </>
        )}

        {open === "movein" && (
          <>
            <AppField label="Desired move-in date" hint={listing.availableFrom ? `Available from ${formatDate(listing.availableFrom)}.` : "Leave empty if you're flexible."}>
              <input type="date" min={today} value={form.desiredMoveIn} onChange={(e) => set("desiredMoveIn", e.target.value)} className={appInput} />
            </AppField>
            <AppField label="How long do you plan to stay? (optional)" hint={`Minimum stay for this room: ${listing.minStayNights} nights.`}>
              <input value={form.stayLength} onChange={(e) => set("stayLength", e.target.value)} placeholder="e.g. 6 months" className={appInput} />
            </AppField>
          </>
        )}

        {open === "disclosures" && (
          <>
            <Notice tone="info" title="Before you apply">
              Applying doesn&apos;t commit you to rent. If the host accepts, you&apos;ll get an offer, then an agreement to review and sign in
              the app. Zoiko Rooms does not take rent: you pay the landlord or agent directly and keep the record here.
            </Notice>
            <AppCheck checked={form.confirmAccurate} onChange={(v) => set("confirmAccurate", v)}>
              The information in my application is true and complete.
            </AppCheck>
            <AppCheck checked={form.confirmProcess} onChange={(v) => set("confirmProcess", v)}>
              I understand the host will see my application and profile, and may ask me questions before deciding.
            </AppCheck>
          </>
        )}

        {isReview && (
          <>
            <RoomSummary
              name={listing.name}
              place={[listing.location, listing.city].filter(Boolean).join(", ")}
              price={`${formatCurrency(mapListingToFindARoomItem(listing, 0).monthlyRent, listing.currency)} / month`}
              image={listing.images?.[0]}
            />
            <KeyValues
              rows={[
                { label: "Move-in", value: form.desiredMoveIn ? formatDate(form.desiredMoveIn) : "Flexible" },
                { label: "People", value: form.occupants || "1" },
                { label: "Stay", value: form.stayLength || "—" },
                { label: "Host", value: listing.ownerName || "Zoiko host" },
              ]}
            />
            <div>
              <div className="mb-1 text-xs font-semibold text-slate-700 dark:text-slate-200">Message the host will see</div>
              <p className="whitespace-pre-wrap rounded-xl bg-slate-50 p-3 text-sm text-slate-700 dark:bg-white/5 dark:text-slate-200">
                {buildApplyMessage(form) || "No message."}
              </p>
            </div>
          </>
        )}

        {isReview && verifyFirst}
        <ErrorText>{error.replace(/\s+--\s+/g, ". ").replace(/\.\s+you/, ". You")}</ErrorText>
      </div>
    </AppScreen>
  );
}
