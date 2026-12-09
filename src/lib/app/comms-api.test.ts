import { describe, expect, it } from "vitest";
import type { RentalConversation, SupportTicket } from "@/lib/types";
import { buildInbox, filterInbox, initials, relativeTime } from "./comms-api";

const conv = (over: Partial<RentalConversation>): RentalConversation => ({
  applicationId: 1,
  guestId: "g1",
  listingId: "L-1",
  listingName: "Bright private room",
  counterpartName: "Sarah K.",
  lastMessageAt: "2026-12-04T10:00:00Z",
  lastMessagePreview: "Hello",
  unreadCount: 0,
  ...over,
});

const ticket = (over: Partial<SupportTicket>): SupportTicket => ({
  ref: "ZR-1",
  category: "account",
  issue: "Login help",
  linkedType: null,
  linkedId: null,
  linkedLabel: "",
  description: "",
  timeSensitive: false,
  replyChannel: "app",
  status: "SUBMITTED",
  actionRequest: null,
  resolution: null,
  createdAt: "2026-12-01T10:00:00Z",
  updatedAt: "2026-12-02T10:00:00Z",
  resolvedAt: null,
  messages: [],
  attachments: [],
  ...over,
});

describe("buildInbox", () => {
  const inbox = buildInbox(
    [conv({ applicationId: 7, counterpartName: "James T.", lastMessageAt: "2026-12-03T10:00:00Z" })],
    [conv({ applicationId: 9, guestId: "g9", lastMessageAt: "2026-12-04T10:00:00Z", unreadCount: 2 })],
    [ticket({ status: "ACTION_REQUIRED" })],
  );

  it("merges every source, newest first", () => {
    expect(inbox.map((i) => i.kind)).toEqual(["tenant", "landlord", "support"]);
  });

  it("links renter and host threads to their own screens", () => {
    expect(inbox[0].href).toMatch(/^\/account\/messages\/host\/9\?/);
    expect(inbox[0].href).toContain("guest=g9");
    expect(inbox[1].href).toMatch(/^\/account\/messages\/renter\/7\?/);
    expect(inbox[1].href).not.toContain("guest=");
  });

  it("counts unread messages and support requests that need the person", () => {
    expect(inbox[0].unread).toBe(2);
    expect(inbox[2].unread).toBe(1);
  });

  it("filters by tab", () => {
    expect(filterInbox(inbox, "tenants").map((i) => i.kind)).toEqual(["tenant"]);
    expect(filterInbox(inbox, "landlords").map((i) => i.kind)).toEqual(["landlord"]);
    expect(filterInbox(inbox, "support").map((i) => i.kind)).toEqual(["support"]);
    expect(filterInbox(inbox, "all")).toHaveLength(3);
  });

  it("puts threads with no messages yet last", () => {
    const list = buildInbox([conv({ applicationId: 1, lastMessageAt: null })], [conv({ applicationId: 2 })], []);
    expect(list[list.length - 1].href).toContain("/renter/1");
  });
});

describe("relativeTime", () => {
  const now = Date.parse("2026-12-04T12:00:00Z");
  it("reads like the design", () => {
    expect(relativeTime("2026-12-04T11:59:30Z", now)).toBe("Just now");
    expect(relativeTime("2026-12-04T11:55:00Z", now)).toBe("5 min ago");
    expect(relativeTime("2026-12-04T11:00:00Z", now)).toBe("1 hour ago");
    expect(relativeTime("2026-12-04T09:00:00Z", now)).toBe("3 hours ago");
    expect(relativeTime("2026-12-03T12:00:00Z", now)).toBe("1 day ago");
    expect(relativeTime("2026-12-02T11:00:00Z", now)).toBe("2 days ago");
  });
  it("handles missing or bad times", () => {
    expect(relativeTime(null, now)).toBe("");
    expect(relativeTime("nope", now)).toBe("");
  });
});

describe("initials", () => {
  it("takes first and last initials", () => {
    expect(initials("Sarah K.")).toBe("SK");
    expect(initials("Priya")).toBe("P");
    expect(initials("")).toBe("?");
  });
});
