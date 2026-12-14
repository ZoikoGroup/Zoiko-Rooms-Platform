import { describe, expect, it } from "vitest";
import { addMonths, upcomingRent } from "./planned-payments";
import type { RentalPaymentObligation } from "@/lib/types";

const ob = (o: Partial<RentalPaymentObligation>): RentalPaymentObligation =>
  ({
    id: 1, obligationType: "RENT", occupancyId: 3, agreementId: null, amount: 4000, outstandingAmount: 4000,
    currency: "GBP", dueDate: "2027-01-02", status: "UPCOMING", ...o,
  }) as RentalPaymentObligation;
const occ = (o = {}) => ({ id: 3, status: "ACTIVE" as const, agreementId: 3, expectedEndDate: "2027-11-02", ...o });

describe("addMonths", () => {
  it("keeps the day and clamps to short months", () => {
    expect(addMonths("2027-01-02", 1)).toBe("2027-02-02");
    expect(addMonths("2027-01-31", 1)).toBe("2027-02-28");
    expect(addMonths("2027-11-15", 3)).toBe("2028-02-15");
  });
});

describe("upcomingRent", () => {
  it("shows the existing payment then plans the next two months", () => {
    const r = upcomingRent([ob({})], [occ()]);
    expect(r.map((x) => [x.dueDate, x.scheduled])).toEqual([["2027-01-02", true], ["2027-02-02", false], ["2027-03-02", false]]);
    expect(r[1]).toMatchObject({ amount: 4000, currency: "GBP" });
  });
  it("plans three months when the latest payment is already paid", () => {
    const r = upcomingRent([ob({ status: "CONFIRMED" })], [occ()]);
    expect(r.map((x) => x.dueDate)).toEqual(["2027-02-02", "2027-03-02", "2027-04-02"]);
    expect(r.every((x) => !x.scheduled)).toBe(true);
  });
  it("stops at the tenancy's end date", () => {
    const r = upcomingRent([ob({ status: "CONFIRMED", dueDate: "2027-10-02" })], [occ()]);
    expect(r.map((x) => x.dueDate)).toEqual(["2027-11-02"]);
  });
  it("counts the first rent that is linked only to the agreement", () => {
    const r = upcomingRent([ob({ occupancyId: null, agreementId: 3, status: "CONFIRMED", dueDate: "2026-12-02" })], [occ()]);
    expect(r.map((x) => x.dueDate)).toEqual(["2027-01-02", "2027-02-02", "2027-03-02"]);
  });
  it("ignores deposits, ended tenancies and tenancies with no rent yet", () => {
    expect(upcomingRent([ob({ obligationType: "DEPOSIT" })], [occ()])).toEqual([]);
    expect(upcomingRent([ob({})], [occ({ status: "ENDED" as never })])).toEqual([]);
    expect(upcomingRent([], [occ()])).toEqual([]);
  });
});
