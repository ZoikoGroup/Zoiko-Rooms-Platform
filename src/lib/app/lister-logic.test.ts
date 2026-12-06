import { describe, expect, it } from "vitest";
import type { Application, HostedListing, RentalConversation, SubletRequest } from "@/lib/types";
import { buildActivity, dashboardCounts, listingStatus, listingSteps, monthlyRent, sortListings, timeAgo } from "@/lib/app/lister-logic";

const app = (over: Partial<Application>): Application =>
  ({
    id: 1,
    listingId: "L-1",
    listingName: "Bright room",
    guestId: "g1",
    guestName: "Sarah K.",
    guestEmail: "",
    guestPartyId: null,
    status: "SUBMITTED",
    message: "",
    desiredMoveIn: null,
    submittedAt: "2026-12-01T10:00:00Z",
    updatedAt: "2026-12-01T10:00:00Z",
    decisions: [],
    offer: null,
    ...over,
  }) as Application;

const convo = (over: Partial<RentalConversation>): RentalConversation => ({
  applicationId: 1,
  guestId: "g1",
  listingId: "L-1",
  listingName: "Bright room",
  counterpartName: "James T.",
  lastMessageAt: "2026-12-02T09:00:00Z",
  lastMessagePreview: "Is the room still free?",
  unreadCount: 0,
  ...over,
});

const sublet = (over: Partial<SubletRequest>): SubletRequest =>
  ({
    id: 7,
    status: "pending_admin_review",
    createdAt: "2026-11-30T08:00:00Z",
    decidedAt: null,
    infoRespondedAt: null,
    currentTenantName: "Priya S.",
    listingName: "Bright room",
    ...over,
  }) as SubletRequest;

describe("dashboardCounts", () => {
  it("counts live listings, waiting applications, open sublets, verification alerts and unread messages", () => {
    const counts = dashboardCounts({
      listings: [{ state: "PUBLISHED" }, { state: "PUBLISHED" }, { state: "EVIDENCE_PENDING" }, { state: "REJECTED" }, { state: "DRAFT" }],
      applications: [{ status: "SUBMITTED" }, { status: "DECIDED" }, { status: "SUBMITTED" }],
      sublets: [{ status: "pending_admin_review" }, { status: "approved" }, { status: "more_information_requested" }],
      conversations: [{ unreadCount: 2 }, { unreadCount: 0 }, { unreadCount: 1 }],
    });
    expect(counts).toEqual({ activeListings: 2, applications: 2, subletRequests: 2, verificationAlerts: 2, unreadMessages: 3 });
  });
});

describe("buildActivity", () => {
  it("merges applications, decisions, messages and sublets newest first", () => {
    const items = buildActivity({
      applications: [
        app({
          id: 3,
          submittedAt: "2026-12-01T10:00:00Z",
          decisions: [{ id: 9, decision: "APPROVED", reasonCode: "", note: "", decidedByAdminId: null, decidedByUserId: 1, decidedAt: "2026-12-03T10:00:00Z" }],
        }),
      ],
      conversations: [convo({ unreadCount: 1 }), convo({ applicationId: 2, lastMessageAt: null })],
      sublets: [sublet({})],
    });
    expect(items.map((i) => i.kind)).toEqual(["decision", "message", "application", "sublet"]);
    expect(items[0].title).toBe("Application accepted");
    expect(items[1]).toMatchObject({ title: "Message from James T.", unread: true, href: "/account/messages" });
    expect(items[2].href).toBe("/account/host/applications?applicationId=3");
  });

  it("respects the limit", () => {
    const items = buildActivity({ applications: [app({ id: 1 }), app({ id: 2 })], conversations: [], sublets: [], limit: 1 });
    expect(items).toHaveLength(1);
  });

  it("uses the decision time for a decided sublet", () => {
    const [item] = buildActivity({ applications: [], conversations: [], sublets: [sublet({ status: "approved", decidedAt: "2026-12-04T00:00:00Z" })] });
    expect(item).toMatchObject({ title: "Sublet request approved", at: "2026-12-04T00:00:00Z" });
  });
});

describe("listing helpers", () => {
  it("labels states the way the design does", () => {
    expect(listingStatus("PUBLISHED")).toEqual({ label: "Live", tone: "success" });
    expect(listingStatus("APPROVED").label).toBe("Pay fee to publish");
    expect(listingStatus("DRAFT").label).toBe("Draft");
  });

  it("uses the agreed monthly rent, else nightly price x 30", () => {
    expect(monthlyRent({ defaultMonthlyRent: 950, pricePerNight: 10 })).toBe(950);
    expect(monthlyRent({ defaultMonthlyRent: null, pricePerNight: 31.5 })).toBe(945);
  });

  it("sorts live listings first", () => {
    const sorted = sortListings([
      { state: "DRAFT", name: "B" },
      { state: "PUBLISHED", name: "Z" },
      { state: "APPROVED", name: "A" },
    ] as Pick<HostedListing, "state" | "name">[]);
    expect(sorted.map((l) => l.state)).toEqual(["PUBLISHED", "APPROVED", "DRAFT"]);
  });

  it("formats relative times", () => {
    const now = new Date("2026-12-04T12:00:00Z");
    expect(timeAgo("2026-12-04T10:00:00Z", now)).toBe("2 hours ago");
    expect(timeAgo("2026-12-02T12:00:00Z", now)).toBe("2 days ago");
    expect(timeAgo("2026-12-04T11:59:50Z", now)).toBe("Just now");
  });
});

describe("listingSteps", () => {
  it("starts a new room on step 1", () => {
    const steps = listingSteps(null);
    expect(steps).toHaveLength(7);
    expect(steps[0].state).toBe("current");
    expect(steps.slice(1).every((s) => s.state === "todo")).toBe(true);
  });

  it("marks finished steps and the first unfinished one as current", () => {
    const steps = listingSteps({
      state: "DRAFT",
      roomId: 4,
      images: ["a.jpg"],
      pricePerNight: 30,
      minStayNights: 90,
      agreementDetails: undefined,
    });
    expect(steps.map((s) => s.state)).toEqual(["done", "done", "done", "current", "todo", "todo", "todo"]);
  });

  it("is all done once the listing is live", () => {
    const steps = listingSteps({
      state: "PUBLISHED",
      roomId: 4,
      images: ["a.jpg"],
      pricePerNight: 30,
      minStayNights: 90,
      agreementDetails: {
        exclusiveUseAreas: "",
        sharedUseAreas: "",
        hostServiceAddress: "1 High St",
        rentDueRule: "",
        renewalRule: "",
        utilities: {},
        houseRules: { guests: "No overnight guests", pets: "", smoking: "", noise: "" } as never,
      },
    });
    expect(steps.every((s) => s.state === "done")).toBe(true);
  });
});
