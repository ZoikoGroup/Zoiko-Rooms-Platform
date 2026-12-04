/**
 * The app's unified "Messages" inbox (client design screen 18): renter threads
 * (the other side is a landlord), host threads (the other side is a tenant) and
 * help & support requests, merged into one list, newest first.
 */

import type { RentalConversation, SupportTicket } from "@/lib/types";

export type InboxKind = "landlord" | "tenant" | "support";
export type InboxFilter = "all" | "tenants" | "landlords" | "support";

export interface InboxItem {
  key: string;
  kind: InboxKind;
  name: string;
  subtitle: string;
  /** ISO time of the latest activity; null when nothing was said yet. */
  at: string | null;
  unread: number;
  href: string;
}

const TICKET_STATUS: Record<SupportTicket["status"], string> = {
  SUBMITTED: "Submitted",
  IN_REVIEW: "In review",
  ACTION_REQUIRED: "Action needed",
  RESOLVED: "Resolved",
  CLOSED: "Closed",
};

export function threadHref(side: "renter" | "host", c: RentalConversation): string {
  const q = new URLSearchParams({ name: c.counterpartName, listing: c.listingName });
  if (side === "host" && c.guestId) q.set("guest", c.guestId);
  return `/account/messages/${side}/${c.applicationId}?${q.toString()}`;
}

function fromConversation(side: "renter" | "host", c: RentalConversation): InboxItem {
  return {
    key: `${side}-${c.applicationId}-${c.guestId}`,
    kind: side === "renter" ? "landlord" : "tenant",
    name: c.counterpartName || (side === "renter" ? "Landlord" : "Tenant"),
    subtitle: c.lastMessagePreview || c.listingName,
    at: c.lastMessageAt,
    unread: c.unreadCount ?? 0,
    href: threadHref(side, c),
  };
}

function fromTicket(t: SupportTicket): InboxItem {
  const last = t.messages.length ? t.messages[t.messages.length - 1] : null;
  // A support reply the person has not answered yet counts as one unread item.
  const awaitingYou = t.status === "ACTION_REQUIRED" || (last != null && last.sender === "SUPPORT" && t.status !== "CLOSED" && t.status !== "RESOLVED");
  return {
    key: `support-${t.ref}`,
    kind: "support",
    name: `Support · ${t.issue || t.category}`,
    subtitle: `${TICKET_STATUS[t.status] ?? t.status} · ${t.ref}`,
    at: t.updatedAt || t.createdAt,
    unread: awaitingYou ? 1 : 0,
    href: "/account/support",
  };
}

export function buildInbox(renter: RentalConversation[], host: RentalConversation[], tickets: SupportTicket[]): InboxItem[] {
  const items = [
    ...renter.map((c) => fromConversation("renter", c)),
    ...host.map((c) => fromConversation("host", c)),
    ...tickets.map(fromTicket),
  ];
  const time = (i: InboxItem) => (i.at ? Date.parse(i.at) || 0 : 0);
  return items.sort((a, b) => time(b) - time(a));
}

export function filterInbox(items: InboxItem[], filter: InboxFilter): InboxItem[] {
  if (filter === "all") return items;
  const kind: InboxKind = filter === "tenants" ? "tenant" : filter === "landlords" ? "landlord" : "support";
  return items.filter((i) => i.kind === kind);
}

/** "Just now", "5 min ago", "2 hours ago", "1 day ago", "3 days ago", then a date. */
export function relativeTime(iso: string | null, now: number = Date.now()): string {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 60) return "Just now";
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} hour${h === 1 ? "" : "s"} ago`;
  const d = Math.floor(h / 24);
  if (d < 7) return `${d} day${d === 1 ? "" : "s"} ago`;
  return new Date(t).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

/** "Sarah K." -> "SK"; one name -> its first letter. */
export function initials(name: string): string {
  const parts = name.replace(/^Support · /, "").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}
