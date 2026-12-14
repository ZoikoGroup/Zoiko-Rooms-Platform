/**
 * Pure helpers for the app-view renter journey screens (Apply, Agreement, Rental
 * record, Payment records, Sublet). The rules are copied from the website's own
 * components (ApplyForRoomModal, ApplicationsManager, SubletRequestsList) so the
 * app and the website always decide the same way. Keep them in step.
 */

import type {
  Offer,
  RentalPaymentObligation,
  RentalTransactionRecord,
  SubletRequest,
  UserApplication,
  UserOccupancy,
} from "@/lib/types";

// ------------------------------------------------------------------ Apply to rent

export type ApplyStepKey = "about" | "household" | "movein" | "disclosures" | "review";

export const APPLY_STEPS: { key: ApplyStepKey; title: string }[] = [
  { key: "about", title: "About you" },
  { key: "household", title: "Household details" },
  { key: "movein", title: "Move-in details" },
  { key: "disclosures", title: "Disclosures" },
  { key: "review", title: "Review & submit" },
];

export interface ApplyForm {
  /** Short introduction to the host (who you are, why you're moving). */
  about: string;
  occupation: string;
  /** Number of people who will live in the room (1+). */
  occupants: string;
  household: string;
  /** YYYY-MM-DD, or "" for no preference. */
  desiredMoveIn: string;
  stayLength: string;
  /** The renter confirms the details are true and understands the process. */
  confirmAccurate: boolean;
  confirmProcess: boolean;
}

export const EMPTY_APPLY_FORM: ApplyForm = {
  about: "",
  occupation: "",
  occupants: "1",
  household: "",
  desiredMoveIn: "",
  stayLength: "",
  confirmAccurate: false,
  confirmProcess: false,
};

/** Backend limit: Application.message is String(2000). */
export const APPLY_MESSAGE_MAX = 2000;

/** The host sees the application as one message, so the steps are written into it, labelled. */
export function buildApplyMessage(form: ApplyForm): string {
  const parts: string[] = [];
  if (form.about.trim()) parts.push(form.about.trim());
  const details: string[] = [];
  if (form.occupation.trim()) details.push(`Occupation: ${form.occupation.trim()}`);
  if (form.occupants.trim()) details.push(`People moving in: ${form.occupants.trim()}`);
  if (form.household.trim()) details.push(`Household: ${form.household.trim()}`);
  if (form.stayLength.trim()) details.push(`Planned length of stay: ${form.stayLength.trim()}`);
  if (details.length) parts.push(details.join("\n"));
  return parts.join("\n\n");
}

/** Error for a step, or null when the person can continue. `today` is YYYY-MM-DD. */
export function validateApplyStep(step: ApplyStepKey, form: ApplyForm, today: string): string | null {
  if (step === "household") {
    const n = Number(form.occupants);
    if (!Number.isInteger(n) || n < 1 || n > 20) return "Enter how many people will live in the room (1 or more).";
  }
  if (step === "movein") {
    // Same rule as ApplyForRoomModal; the backend rejects past dates too.
    if (form.desiredMoveIn && form.desiredMoveIn < today) return "Desired move-in date cannot be in the past.";
  }
  if (step === "disclosures") {
    if (!form.confirmAccurate || !form.confirmProcess) return "Please confirm both statements to continue.";
  }
  if (step === "review" || step === "about" || step === "household") {
    if (buildApplyMessage(form).length > APPLY_MESSAGE_MAX)
      return `Your answers are too long for the host message (${APPLY_MESSAGE_MAX} characters). Please shorten them.`;
  }
  return null;
}

/** First step with a problem (for Submit), or null. */
export function firstInvalidApplyStep(form: ApplyForm, today: string): { step: ApplyStepKey; error: string } | null {
  for (const s of APPLY_STEPS) {
    const error = validateApplyStep(s.key, form, today);
    if (error) return { step: s.key, error };
  }
  return null;
}

// ------------------------------------------------------- applications & agreement

/** Same lists as ApplicationsManager. */
export const RENTER_SIGNABLE_AGREEMENT_STATUSES = ["SENT", "PARTIALLY_EXECUTED", "AMENDMENT_PENDING"];
export const RENTER_PAYABLE_AGREEMENT_STATUSES = ["PAYMENT_IN_PROGRESS", "PAYMENT_PENDING"];

export type ApplicationStageKey =
  | "submitted"
  | "review"
  | "offer"
  | "agrpending"
  | "sign"
  | "pay"
  | "formal"
  | "closed"
  | "withdrawn"
  | "notsel"
  | "odecl"
  | "oexp";

export interface ApplicationStage {
  key: ApplicationStageKey;
  label: string;
  tone: "success" | "warning" | "neutral" | "primary" | "accent";
  /** The renter has something to do. */
  action: boolean;
  /** No longer in progress. */
  closed: boolean;
}

const STAGE_META: Record<ApplicationStageKey, Omit<ApplicationStage, "key">> = {
  submitted: { label: "Submitted", tone: "primary", action: false, closed: false },
  review: { label: "In review", tone: "primary", action: false, closed: false },
  offer: { label: "Offer received", tone: "accent", action: true, closed: false },
  agrpending: { label: "Agreement being prepared", tone: "primary", action: false, closed: false },
  sign: { label: "Ready to sign", tone: "accent", action: true, closed: false },
  pay: { label: "Move-in payment due", tone: "warning", action: true, closed: false },
  formal: { label: "Signed", tone: "success", action: false, closed: false },
  closed: { label: "Tenancy active", tone: "success", action: false, closed: true },
  withdrawn: { label: "Withdrawn", tone: "neutral", action: false, closed: true },
  notsel: { label: "Not selected", tone: "neutral", action: false, closed: true },
  odecl: { label: "Offer declined", tone: "neutral", action: false, closed: true },
  oexp: { label: "Offer expired", tone: "neutral", action: false, closed: true },
};

/** Mirrors ApplicationsManager's status resolution. */
export function applicationStage(raw: UserApplication): ApplicationStage {
  const offerStatus = raw.offerStatus as string | null;
  const agreementStatus = raw.agreementStatus as string | null;
  const hasLiveDeal =
    (offerStatus === "SENT" || offerStatus === "ACCEPTED" || offerStatus === "COUNTERED") &&
    agreementStatus !== "SIGNED" &&
    agreementStatus !== "ACTIVE";
  const tenancyStarted = agreementStatus === "SIGNED" || agreementStatus === "ACTIVE";

  let key: ApplicationStageKey = "submitted";
  if (raw.status === "WITHDRAWN") key = "withdrawn";
  else if (raw.decision === "REJECTED" && !tenancyStarted) key = "notsel";
  else if (raw.status === "DECIDED" && raw.decision === "APPROVED" && !offerStatus && !agreementStatus) key = "review";
  else if (raw.status === "DECIDED" && !hasLiveDeal) {
    if (offerStatus === "DECLINED") key = "odecl";
    else if (offerStatus === "EXPIRED") key = "oexp";
    else if (tenancyStarted) key = "closed";
    else key = "notsel";
  } else if (agreementStatus) {
    if (RENTER_SIGNABLE_AGREEMENT_STATUSES.includes(agreementStatus)) key = "sign";
    else if (RENTER_PAYABLE_AGREEMENT_STATUSES.includes(agreementStatus)) key = "pay";
    else if (agreementStatus === "SIGNED") key = "formal";
    else key = "agrpending";
  } else if (offerStatus) {
    if (offerStatus === "SENT") key = "offer";
    else if (offerStatus === "ACCEPTED") key = "agrpending";
    else if (offerStatus === "COUNTERED") key = "review";
    else if (offerStatus === "DECLINED") key = "odecl";
    else if (offerStatus === "EXPIRED") key = "oexp";
  }
  return { key, ...STAGE_META[key] };
}

/** The offer's newest terms (same as ApplicationsManager.latestOfferTerms). */
export function latestOfferTerms(offer: Offer): Offer["terms"][number] | null {
  return offer.terms.reduce<Offer["terms"][number] | null>((best, t) => (!best || t.version > best.version ? t : best), null);
}

/** "ZR-AGR-00012 · v1", as the website labels agreements. */
export function agreementLabel(agreementId: number, version?: number | null) {
  return `ZR-AGR-${String(agreementId).padStart(5, "0")}${version ? ` · v${version}` : ""}`;
}

// ---------------------------------------------------------------- rental record

export interface TimelineItem {
  title: string;
  date: string | null;
  state: "done" | "current" | "todo";
  current?: boolean;
}

/**
 * The design's rental timeline: Application submitted, accepted, agreement signed,
 * move-in (Current while the tenancy is active), move-out. Built from the record's
 * own dates; steps without a date yet are "todo".
 */
export function buildRentalTimeline(record: RentalTransactionRecord, today: string): TimelineItem[] {
  const app = record.application;
  const offer = app?.offer ?? null;
  const agreement = offer?.agreement ?? null;
  const occ = record.occupancy;
  const approved = app?.decisions?.find((d) => d.decision === "APPROVED");
  const acceptedAt = approved?.decidedAt ?? (offer && offer.status === "ACCEPTED" ? offer.createdAt : null);
  const signedAt =
    agreement?.signedByRenterAt && agreement?.signedByProviderAt
      ? agreement.signedByRenterAt > agreement.signedByProviderAt
        ? agreement.signedByRenterAt
        : agreement.signedByProviderAt
      : null;

  const items: TimelineItem[] = [];
  items.push({ title: "Application submitted", date: app?.submittedAt ?? null, state: app ? "done" : "todo" });
  items.push({ title: "Application accepted", date: acceptedAt, state: acceptedAt || offer ? "done" : "todo" });
  items.push({ title: "Agreement signed", date: signedAt, state: signedAt ? "done" : "todo" });

  const movedIn = !!occ.moveInDate && occ.moveInDate <= today && occ.status !== "PENDING_MOVE_IN" && occ.status !== "CANCELLED";
  const ended = occ.status === "ENDED" || !!occ.moveOutDate;
  items.push({
    title: "Move-in",
    date: occ.moveInDate,
    state: movedIn ? (ended ? "done" : "current") : "todo",
    current: movedIn && !ended,
  });
  items.push({
    title: occ.status === "CANCELLED" ? "Cancelled" : "Move-out",
    date: occ.moveOutDate ?? occ.endedAt ?? occ.expectedEndDate,
    state: ended || occ.status === "CANCELLED" ? "done" : "todo",
  });

  // Exactly one "current" step: the first not-done step, unless the tenancy is live.
  if (!items.some((i) => i.state === "current")) {
    const next = items.find((i) => i.state === "todo");
    if (next && occ.status !== "CANCELLED") next.state = "current";
  }
  return items;
}

// ------------------------------------------------------------- payment records

export const PAID_STATUSES = ["CONFIRMED", "WAIVED"];
export const RECORDED_STATUSES = ["PAYER_RECORDED", "RECIPIENT_CONFIRMATION_PENDING", "PARTIALLY_PAID"];

export function paymentChip(o: RentalPaymentObligation): { label: string; tone: "success" | "warning" | "neutral" | "primary" | "accent" } {
  switch (o.status) {
    case "CONFIRMED":
      return { label: "Paid", tone: "success" };
    case "WAIVED":
      return { label: "Waived", tone: "neutral" };
    case "PAYER_RECORDED":
    case "RECIPIENT_CONFIRMATION_PENDING":
      return { label: "Awaiting confirmation", tone: "primary" };
    case "PARTIALLY_PAID":
      return { label: "Part paid", tone: "warning" };
    case "OVERDUE":
      return { label: "Overdue", tone: "accent" };
    case "DUE":
      return { label: "Due", tone: "warning" };
    case "DISPUTED":
      return { label: "Disputed", tone: "accent" };
    case "UPCOMING":
      return { label: "Upcoming", tone: "neutral" };
    default:
      return { label: o.status.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase()), tone: "neutral" };
  }
}

/** The renter's own latest record on an obligation (a receipt attaches to it). */
export function latestOwnRecord(o: RentalPaymentObligation) {
  const own = o.records.filter((r) => !o.tenantGuestId || r.declaredByGuestId === o.tenantGuestId);
  const list = own.length ? own : o.records;
  return list.reduce<(typeof list)[number] | null>((best, r) => (!best || r.createdAt > best.createdAt ? r : best), null);
}

/** "Jun 2025" from a due date (YYYY-MM-DD). */
export function monthLabel(isoDate: string) {
  const [y, m] = isoDate.split("-").map(Number);
  if (!y || !m) return isoDate;
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-GB", { month: "short", year: "numeric", timeZone: "UTC" });
}

// ------------------------------------------------------------------- sublets

/** Same open statuses and rules as SubletRequestsList.subletBlockReason. */
export const OPEN_SUBLET_STATUSES = [
  "pending_verification",
  "awaiting_co_tenant",
  "pending_admin_review",
  "more_information_requested",
  "tenant_response_submitted",
];

export function subletBlockReason(occ: UserOccupancy, requests: SubletRequest[], today: string): string | null {
  if (occ.reassignedViaSubletRequestId) return "You received this room through a sublet handover -- it can't be sublet again.";
  if (occ.status !== "ACTIVE") return "Only an active rental can be sublet.";
  const daysLeft = occ.expectedEndDate ? Math.round((Date.parse(occ.expectedEndDate) - Date.parse(today)) / 86400000) : null;
  if (daysLeft === null || daysLeft < 30) return "A sublet needs at least 30 nights left on the agreement.";
  if (requests.some((r) => r.currentOccupancyId === occ.id && OPEN_SUBLET_STATUSES.includes(r.status)))
    return "There's already an open sublet request for this rental.";
  return null;
}

/** Same date rules as the website's sublet wizard (step 3). */
export function validateSubletDates(occ: UserOccupancy | undefined, from: string, to: string): string | null {
  if (!from || !to) return "Please enter both the start and end dates.";
  if (occ?.moveInDate && from < occ.moveInDate) return "The start date cannot be before your rental start date.";
  if (occ?.expectedEndDate && to > occ.expectedEndDate) return "The end date cannot be after your rental end date.";
  if (to <= from) return "The end date must be after the start date.";
  return null;
}

export const SUBLET_REASONS = ["Work assignment", "Study or training", "Travel", "Family reasons", "Health reasons", "Other"];

export function buildSubletReason(reason: string, details: string, subtenantName: string): string {
  const parts = [reason.trim()];
  if (subtenantName.trim()) parts.push(`Proposed subtenant: ${subtenantName.trim()}.`);
  if (details.trim()) parts.push(details.trim());
  return parts.filter(Boolean).join(" — ");
}

/** Labels as SubletRequestsList.STATUS_META. */
const SUBLET_STATUS: Record<string, { label: string; tone: "success" | "warning" | "neutral" | "primary" | "accent" }> = {
  draft: { label: "Draft", tone: "neutral" },
  pending_verification: { label: "Submitted", tone: "primary" },
  pending_admin_review: { label: "Under review", tone: "primary" },
  tenant_response_submitted: { label: "Under review", tone: "primary" },
  more_information_requested: { label: "Information requested", tone: "warning" },
  approved: { label: "Approved", tone: "success" },
  rejected: { label: "Not approved", tone: "neutral" },
  withdrawn: { label: "Withdrawn", tone: "neutral" },
  expired: { label: "Expired", tone: "neutral" },
  superseded: { label: "Superseded", tone: "neutral" },
  cancelled_by_authority: { label: "Cancelled", tone: "neutral" },
  awaiting_co_tenant: { label: "Awaiting co-tenant", tone: "warning" },
  declined_by_co_tenant: { label: "Declined by co-tenant", tone: "neutral" },
  ended: { label: "Ended", tone: "neutral" },
};

export function subletStatus(status: string) {
  return SUBLET_STATUS[status] ?? { label: status.replace(/_/g, " "), tone: "neutral" as const };
}

/** Request submitted -> Under review -> Approved / Declined (the design's three steps). */
export function buildSubletTimeline(r: SubletRequest): TimelineItem[] {
  const decided = ["approved", "rejected", "declined_by_co_tenant", "ended"].includes(r.status);
  const closedEarly = ["withdrawn", "expired", "superseded", "cancelled_by_authority"].includes(r.status);
  const submitted = r.status !== "draft";
  const finalTitle =
    r.status === "approved" || r.status === "ended"
      ? "Approved"
      : r.status === "rejected" || r.status === "declined_by_co_tenant"
        ? "Declined"
        : closedEarly
          ? subletStatus(r.status).label
          : "Approved / Declined";
  return [
    { title: "Request submitted", date: submitted ? r.createdAt : null, state: submitted ? "done" : "current" },
    {
      title: r.status === "more_information_requested" ? "More information requested" : "Under review",
      date: r.status === "more_information_requested" ? r.infoRequestedAt : r.infoRespondedAt,
      state: !submitted ? "todo" : decided || closedEarly ? "done" : "current",
    },
    {
      title: finalTitle,
      date: r.decidedAt ?? r.withdrawnAt ?? r.expiredAt ?? null,
      state: decided || closedEarly ? "done" : "todo",
    },
  ];
}
