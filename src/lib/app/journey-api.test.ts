import { describe, expect, it } from "vitest";
import type { RentalTransactionRecord, SubletRequest, UserApplication, UserOccupancy } from "@/lib/types";
import {
  EMPTY_APPLY_FORM,
  applicationStage,
  buildApplyMessage,
  buildRentalTimeline,
  buildSubletReason,
  buildSubletTimeline,
  firstInvalidApplyStep,
  monthLabel,
  subletBlockReason,
  validateApplyStep,
  validateSubletDates,
} from "./journey-api";

const TODAY = "2026-12-04";

describe("apply to rent", () => {
  it("puts the steps into one labelled host message", () => {
    const msg = buildApplyMessage({ ...EMPTY_APPLY_FORM, about: "Hi, I'm Sam.", occupation: "Nurse", occupants: "2", stayLength: "6 months" });
    expect(msg).toBe("Hi, I'm Sam.\n\nOccupation: Nurse\nPeople moving in: 2\nPlanned length of stay: 6 months");
  });

  it("rejects a past move-in date like the website", () => {
    expect(validateApplyStep("movein", { ...EMPTY_APPLY_FORM, desiredMoveIn: "2026-12-03" }, TODAY)).toMatch(/past/);
    expect(validateApplyStep("movein", { ...EMPTY_APPLY_FORM, desiredMoveIn: TODAY }, TODAY)).toBeNull();
    expect(validateApplyStep("movein", EMPTY_APPLY_FORM, TODAY)).toBeNull();
  });

  it("needs a sensible number of occupants and both confirmations", () => {
    expect(validateApplyStep("household", { ...EMPTY_APPLY_FORM, occupants: "0" }, TODAY)).not.toBeNull();
    expect(validateApplyStep("disclosures", { ...EMPTY_APPLY_FORM, confirmAccurate: true }, TODAY)).not.toBeNull();
    expect(firstInvalidApplyStep({ ...EMPTY_APPLY_FORM, confirmAccurate: true, confirmProcess: true }, TODAY)).toBeNull();
  });

  it("stops a message over the 2000-character backend limit", () => {
    const res = firstInvalidApplyStep({ ...EMPTY_APPLY_FORM, about: "x".repeat(2001), confirmAccurate: true, confirmProcess: true }, TODAY);
    expect(res?.step).toBe("about");
  });
});

const app = (over: Partial<UserApplication>): UserApplication => ({
  id: 1,
  listingId: "L-1",
  listingName: "Room",
  status: "SUBMITTED",
  message: "",
  desiredMoveIn: null,
  submittedAt: "2026-11-01T10:00:00Z",
  updatedAt: "2026-11-01T10:00:00Z",
  offerId: null,
  offerStatus: null,
  agreementId: null,
  agreementStatus: null,
  ...over,
});

describe("application stage (same as ApplicationsManager)", () => {
  it("maps the main states", () => {
    expect(applicationStage(app({})).key).toBe("submitted");
    expect(applicationStage(app({ status: "WITHDRAWN" })).key).toBe("withdrawn");
    expect(applicationStage(app({ status: "DECIDED", decision: "REJECTED" })).key).toBe("notsel");
    expect(applicationStage(app({ status: "DECIDED", decision: "APPROVED" })).key).toBe("review");
    expect(applicationStage(app({ status: "DECIDED", decision: "APPROVED", offerStatus: "SENT" })).key).toBe("offer");
    expect(applicationStage(app({ status: "DECIDED", decision: "APPROVED", offerStatus: "ACCEPTED", agreementStatus: "SENT" })).key).toBe("sign");
    expect(applicationStage(app({ status: "DECIDED", decision: "APPROVED", offerStatus: "ACCEPTED", agreementStatus: "PAYMENT_PENDING" })).key).toBe("pay");
    expect(applicationStage(app({ status: "DECIDED", decision: "APPROVED", offerStatus: "ACCEPTED", agreementStatus: "SIGNED" })).key).toBe("closed");
  });

  it("only offers signing for signable agreements", () => {
    expect(applicationStage(app({ status: "DECIDED", decision: "APPROVED", offerStatus: "ACCEPTED", agreementStatus: "DRAFT" })).key).toBe("agrpending");
  });
});

const occ = (over: Partial<UserOccupancy> = {}): UserOccupancy => ({
  id: 7,
  listingId: "L-1",
  roomId: 2,
  status: "ACTIVE",
  moveInDate: "2026-06-01",
  expectedEndDate: "2027-06-01",
  moveOutDate: null,
  createdAt: "2026-05-01T00:00:00Z",
  endedAt: null,
  agreementId: 3,
  currency: "GBP",
  reassignedViaSubletRequestId: null,
  ...over,
});

describe("sublets (same rules as SubletRequestsList)", () => {
  it("blocks rentals that can't be sublet", () => {
    expect(subletBlockReason(occ(), [], TODAY)).toBeNull();
    expect(subletBlockReason(occ({ status: "ENDED" }), [], TODAY)).toMatch(/active/);
    expect(subletBlockReason(occ({ expectedEndDate: "2026-12-20" }), [], TODAY)).toMatch(/30 nights/);
    expect(subletBlockReason(occ({ reassignedViaSubletRequestId: 4 }), [], TODAY)).toMatch(/handover/);
    expect(subletBlockReason(occ(), [{ currentOccupancyId: 7, status: "pending_admin_review" } as SubletRequest], TODAY)).toMatch(/already/);
  });

  it("keeps sublet dates inside the rental", () => {
    expect(validateSubletDates(occ(), "", "")).toMatch(/both/);
    expect(validateSubletDates(occ(), "2026-05-01", "2026-12-31")).toMatch(/start/);
    expect(validateSubletDates(occ(), "2026-12-10", "2027-07-01")).toMatch(/end date cannot/);
    expect(validateSubletDates(occ(), "2026-12-10", "2026-12-10")).toMatch(/after/);
    expect(validateSubletDates(occ(), "2026-12-10", "2027-03-31")).toBeNull();
  });

  it("builds the reason and the three-step status", () => {
    expect(buildSubletReason("Work assignment", "3 months away", "Alex")).toBe("Work assignment — Proposed subtenant: Alex. — 3 months away");
    const t = buildSubletTimeline({ status: "pending_admin_review", createdAt: "2026-11-01", infoRequestedAt: null, infoRespondedAt: null, decidedAt: null, withdrawnAt: null, expiredAt: null } as SubletRequest);
    expect(t.map((i) => i.state)).toEqual(["done", "current", "todo"]);
    const done = buildSubletTimeline({ status: "approved", createdAt: "2026-11-01", decidedAt: "2026-11-05" } as SubletRequest);
    expect(done[2]).toMatchObject({ title: "Approved", state: "done" });
  });
});

describe("rental timeline", () => {
  const record = (o: Partial<UserOccupancy>, signed = true) =>
    ({
      occupancy: { ...occ(), guestId: "g", guestName: "", offerId: 1, listingName: "", propertyAddress: "", propertyCity: "", ...o },
      application: {
        submittedAt: "2026-04-01T00:00:00Z",
        decisions: [{ decision: "APPROVED", decidedAt: "2026-04-05T00:00:00Z" }],
        offer: {
          status: "ACCEPTED",
          createdAt: "2026-04-06T00:00:00Z",
          agreement: signed ? { signedByRenterAt: "2026-04-10T00:00:00Z", signedByProviderAt: "2026-04-12T00:00:00Z" } : null,
        },
      },
    }) as unknown as RentalTransactionRecord;

  it("marks move-in as current during an active tenancy", () => {
    const t = buildRentalTimeline(record({}), TODAY);
    expect(t.map((i) => i.state)).toEqual(["done", "done", "done", "current", "todo"]);
    expect(t[2].date).toBe("2026-04-12T00:00:00Z");
  });

  it("makes the next step current before move-in", () => {
    const t = buildRentalTimeline(record({ status: "PENDING_MOVE_IN", moveInDate: "2027-01-01" }, false), TODAY);
    expect(t.map((i) => i.state)).toEqual(["done", "done", "current", "todo", "todo"]);
  });
});

it("formats month labels", () => {
  expect(monthLabel("2025-06-01")).toBe("Jun 2025");
});
