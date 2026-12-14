import type { RentalPaymentObligation, UserOccupancy } from "@/lib/types";

/** One line in "Your next 3 months": either a rent payment that already exists, or one planned from the tenancy's
 *  monthly pattern that the system creates closer to its due date. */
export interface UpcomingRent {
  key: string;
  occupancyId: number;
  dueDate: string; // yyyy-mm-dd
  amount: number;
  currency: string;
  /** True when the payment already exists (it can be paid); false when it is only planned. */
  scheduled: boolean;
  obligationId: number | null;
}

const OPEN_RENT = new Set(["UPCOMING", "DUE"]);

const iso = (d: Date) =>
  `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;

/** `base` plus `months` calendar months, keeping its day of the month (a 31st becomes the month's last day). */
export function addMonths(base: string, months: number): string {
  const [y, m, d] = base.slice(0, 10).split("-").map(Number);
  const target = new Date(Date.UTC(y, m - 1 + months, 1));
  const last = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0)).getUTCDate();
  target.setUTCDate(Math.min(d, last));
  return iso(target);
}

/** The next `months` rent payments for each active tenancy: those that already exist and are not yet paid, then the
 *  months after the latest one, planned from its amount and day of the month, never past the tenancy's end date.
 *  Planned months are only a preview: nothing is created or charged until the system creates the real payment. */
export function upcomingRent(
  obligations: RentalPaymentObligation[],
  occupancies: Pick<UserOccupancy, "id" | "status" | "agreementId" | "expectedEndDate">[],
  months = 3,
): UpcomingRent[] {
  const out: UpcomingRent[] = [];
  for (const occ of occupancies) {
    if (occ.status !== "ACTIVE") continue;
    const rent = obligations.filter(
      (o) =>
        o.obligationType === "RENT" &&
        (o.occupancyId === occ.id || (occ.agreementId != null && o.agreementId === occ.agreementId)),
    );
    if (rent.length === 0) continue;
    const latest = rent.reduce((a, b) => (b.dueDate > a.dueDate ? b : a));
    const open = rent
      .filter((o) => OPEN_RENT.has(o.status))
      .sort((a, b) => a.dueDate.localeCompare(b.dueDate))
      .slice(0, months);
    for (const o of open) {
      out.push({
        key: `o${o.id}`, occupancyId: occ.id, dueDate: o.dueDate.slice(0, 10), amount: o.outstandingAmount || o.amount,
        currency: o.currency, scheduled: true, obligationId: o.id,
      });
    }
    const end = occ.expectedEndDate ? occ.expectedEndDate.slice(0, 10) : null;
    for (let i = 1; out.filter((x) => x.occupancyId === occ.id).length < months; i++) {
      const due = addMonths(latest.dueDate, i);
      if (end && due > end) break;
      out.push({
        key: `p${occ.id}-${due}`, occupancyId: occ.id, dueDate: due, amount: latest.amount, currency: latest.currency,
        scheduled: false, obligationId: null,
      });
    }
  }
  return out.sort((a, b) => a.dueDate.localeCompare(b.dueDate));
}
