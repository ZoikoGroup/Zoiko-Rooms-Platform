/**
 * Pure logic behind the lister (landlord / agent) app-view screens: dashboard counts,
 * the recent-activity feed, listing status chips and the 7 "List a room" steps.
 * No fetching here, so it can be unit-tested (lister-logic.test.ts).
 */

import type { Application, HostedListing, ListingState, RentalConversation, SubletRequest, SubletRequestStatus } from "@/lib/types";

// ------------------------------------------------------------------ listings

export type ChipTone = "success" | "warning" | "neutral" | "primary" | "accent";

/** The chip shown on a listing card, in the design's words. */
export function listingStatus(state: ListingState): { label: string; tone: ChipTone } {
  switch (state) {
    case "PUBLISHED":
      return { label: "Live", tone: "success" };
    case "APPROVED":
      return { label: "Pay fee to publish", tone: "primary" };
    case "REVIEW":
      return { label: "In review", tone: "warning" };
    case "EVIDENCE_PENDING":
      return { label: "Verification needed", tone: "warning" };
    case "REJECTED":
      return { label: "Changes needed", tone: "accent" };
    case "PAUSED":
      return { label: "Paused", tone: "neutral" };
    case "SUSPENDED":
      return { label: "Suspended", tone: "accent" };
    case "WITHDRAWN":
      return { label: "Withdrawn", tone: "neutral" };
    case "ARCHIVED":
      return { label: "Archived", tone: "neutral" };
    case "DRAFT":
    default:
      return { label: "Draft", tone: "neutral" };
  }
}

/** Listing states that need the lister to act on verification. */
const VERIFICATION_ALERT_STATES: ListingState[] = ["EVIDENCE_PENDING", "REJECTED", "SUSPENDED"];

export function needsVerificationAttention(l: Pick<HostedListing, "state">): boolean {
  return VERIFICATION_ALERT_STATES.includes(l.state);
}

/** Monthly rent as the design shows it ("£950 / month"). */
export function monthlyRent(l: Pick<HostedListing, "defaultMonthlyRent" | "pricePerNight">): number {
  if (l.defaultMonthlyRent && l.defaultMonthlyRent > 0) return l.defaultMonthlyRent;
  return Math.round((l.pricePerNight || 0) * 30);
}

/** Live first, then ones that need action, then the rest; archived last. */
export function sortListings<T extends Pick<HostedListing, "state" | "name">>(listings: T[]): T[] {
  const rank: Record<string, number> = {
    PUBLISHED: 0,
    APPROVED: 1,
    EVIDENCE_PENDING: 2,
    REJECTED: 2,
    SUSPENDED: 2,
    REVIEW: 3,
    DRAFT: 4,
    PAUSED: 5,
    WITHDRAWN: 6,
    ARCHIVED: 7,
  };
  return [...listings].sort((a, b) => (rank[a.state] ?? 9) - (rank[b.state] ?? 9) || a.name.localeCompare(b.name));
}

// ----------------------------------------------------------------- dashboard

/** Sublet requests still waiting on someone (not decided or closed). */
const OPEN_SUBLET: SubletRequestStatus[] = [
  "pending_verification",
  "pending_admin_review",
  "more_information_requested",
  "tenant_response_submitted",
  "awaiting_co_tenant",
];

export function isOpenSublet(s: Pick<SubletRequest, "status">): boolean {
  return OPEN_SUBLET.includes(s.status);
}

export interface DashboardCounts {
  activeListings: number;
  applications: number;
  subletRequests: number;
  verificationAlerts: number;
  unreadMessages: number;
}

export function dashboardCounts(input: {
  listings: Pick<HostedListing, "state">[];
  applications: Pick<Application, "status">[];
  sublets: Pick<SubletRequest, "status">[];
  conversations: Pick<RentalConversation, "unreadCount">[];
}): DashboardCounts {
  return {
    activeListings: input.listings.filter((l) => l.state === "PUBLISHED").length,
    // Applications waiting for the lister's decision.
    applications: input.applications.filter((a) => a.status === "SUBMITTED").length,
    subletRequests: input.sublets.filter(isOpenSublet).length,
    verificationAlerts: input.listings.filter(needsVerificationAttention).length,
    unreadMessages: input.conversations.reduce((n, c) => n + (c.unreadCount || 0), 0),
  };
}

// ------------------------------------------------------------------ activity

export type ActivityKind = "application" | "decision" | "message" | "sublet" | "listing";

export interface ActivityItem {
  id: string;
  kind: ActivityKind;
  title: string;
  detail: string;
  /** ISO time, newest first. */
  at: string;
  href: string;
  unread?: boolean;
}

function subletTitle(s: Pick<SubletRequest, "status">): string {
  switch (s.status) {
    case "approved":
      return "Sublet request approved";
    case "rejected":
      return "Sublet request declined";
    case "more_information_requested":
      return "More information requested on a sublet";
    case "tenant_response_submitted":
      return "Tenant replied on a sublet request";
    case "withdrawn":
      return "Sublet request withdrawn";
    default:
      return "Sublet request";
  }
}

/**
 * The lister's recent activity, newest first: new applications and decisions,
 * renter messages, and sublet requests. Listings carry no timestamps, so they are
 * shown as "needs attention" items by the screens instead of in this feed.
 */
export function buildActivity(input: {
  applications: Application[];
  conversations: RentalConversation[];
  sublets: SubletRequest[];
  limit?: number;
}): ActivityItem[] {
  const items: ActivityItem[] = [];
  for (const a of input.applications) {
    items.push({
      id: `app-${a.id}`,
      kind: "application",
      title: "New application",
      detail: `${a.guestName || "A renter"} applied for ${a.listingName}`,
      at: a.submittedAt,
      href: `/account/host/applications?applicationId=${a.id}`,
    });
    const decision = [...(a.decisions ?? [])].sort((x, y) => (x.decidedAt ?? "").localeCompare(y.decidedAt ?? "")).pop();
    if (decision?.decidedAt) {
      items.push({
        id: `dec-${a.id}-${decision.id}`,
        kind: "decision",
        title: decision.decision === "APPROVED" ? "Application accepted" : "Application declined",
        detail: `${a.guestName || "Renter"} · ${a.listingName}`,
        at: decision.decidedAt,
        href: `/account/host/applications?applicationId=${a.id}`,
      });
    }
  }
  for (const c of input.conversations) {
    if (!c.lastMessageAt) continue;
    items.push({
      id: `msg-${c.applicationId}-${c.guestId}`,
      kind: "message",
      title: `Message from ${c.counterpartName || "tenant"}`,
      detail: c.lastMessagePreview || c.listingName,
      at: c.lastMessageAt,
      href: "/account/messages",
      unread: c.unreadCount > 0,
    });
  }
  for (const s of input.sublets) {
    items.push({
      id: `sub-${s.id}`,
      kind: "sublet",
      title: subletTitle(s),
      detail: `${s.currentTenantName || "Tenant"} · ${s.listingName}`,
      at: s.decidedAt ?? s.infoRespondedAt ?? s.createdAt,
      href: "/account/host/sublet-requests",
    });
  }
  items.sort((a, b) => b.at.localeCompare(a.at));
  return input.limit ? items.slice(0, input.limit) : items;
}

/** "2 hours ago", "3 days ago", as in the design. */
export function timeAgo(iso: string, now: Date = new Date()): string {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "";
  const s = Math.max(0, Math.round((now.getTime() - t) / 1000));
  if (s < 60) return "Just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} minute${m === 1 ? "" : "s"} ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} hour${h === 1 ? "" : "s"} ago`;
  const d = Math.round(h / 24);
  if (d < 30) return `${d} day${d === 1 ? "" : "s"} ago`;
  const mo = Math.round(d / 30);
  if (mo < 12) return `${mo} month${mo === 1 ? "" : "s"} ago`;
  const y = Math.round(mo / 12);
  return `${y} year${y === 1 ? "" : "s"} ago`;
}

// ----------------------------------------------------- "List a room" stepper

export type StepState = "done" | "current" | "todo";

export interface ListingStep {
  key: "property" | "room" | "pricing" | "rules" | "legal" | "documents" | "publish";
  title: string;
  subtitle: string;
  state: StepState;
}

export const LIST_A_ROOM_STEPS: Omit<ListingStep, "state">[] = [
  { key: "property", title: "Property details", subtitle: "Address, property type" },
  { key: "room", title: "Room details", subtitle: "Size, photos, amenities" },
  { key: "pricing", title: "Availability & pricing", subtitle: "When it's available" },
  { key: "rules", title: "House rules", subtitle: "Set clear expectations" },
  { key: "legal", title: "Legal & jurisdiction", subtitle: "Local requirements" },
  { key: "documents", title: "Documents & verification", subtitle: "Upload documents" },
  { key: "publish", title: "Preview & publish", subtitle: "Review and go live" },
];

const AFTER_SUBMIT: ListingState[] = ["REVIEW", "APPROVED", "PUBLISHED", "PAUSED"];

/**
 * Which of the 7 steps a listing has finished. With no listing yet (a new room),
 * every step is to do and the first is current. Exactly one step is "current":
 * the first that isn't done (none once the listing is live).
 */
export function listingSteps(
  listing: Pick<HostedListing, "state" | "roomId" | "images" | "pricePerNight" | "minStayNights" | "agreementDetails"> | null,
  eligibility?: { eligible: boolean } | null,
): ListingStep[] {
  const done: Record<ListingStep["key"], boolean> = {
    property: false,
    room: false,
    pricing: false,
    rules: false,
    legal: false,
    documents: false,
    publish: false,
  };
  if (listing) {
    const ad = listing.agreementDetails;
    const rules = ad?.houseRules;
    done.property = listing.roomId != null;
    done.room = listing.roomId != null && (listing.images?.length ?? 0) > 0;
    done.pricing = listing.pricePerNight > 0 && listing.minStayNights >= 30;
    done.rules = !!rules && Object.values(rules).some((v) => typeof v === "string" && v.trim() !== "");
    done.legal = !!ad && [ad.rentDueRule, ad.renewalRule, ad.hostServiceAddress].some((v) => !!v && v.trim() !== "");
    done.documents = AFTER_SUBMIT.includes(listing.state) || !!eligibility?.eligible;
    done.publish = listing.state === "PUBLISHED";
  }
  let currentSet = false;
  return LIST_A_ROOM_STEPS.map((s) => {
    let state: StepState = done[s.key] ? "done" : "todo";
    if (state === "todo" && !currentSet) {
      state = "current";
      currentSet = true;
    }
    return { ...s, state };
  });
}
