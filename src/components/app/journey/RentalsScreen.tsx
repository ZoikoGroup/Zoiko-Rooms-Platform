"use client";

import { useCallback, useEffect, useState } from "react";
import { Home, KeyRound } from "lucide-react";
import { AppButton, AppCard, AppEmpty, AppError, AppLoading, AppScreen, Chip } from "@/components/app/ui";
import type { UserOccupancy } from "@/lib/types";
import { errorMessage, listOccupancies } from "@/lib/user-api";
import { formatDate } from "@/lib/utils";

export const OCCUPANCY_CHIP: Record<string, { label: string; tone: "success" | "primary" | "neutral" | "warning" }> = {
  ACTIVE: { label: "Current", tone: "success" },
  PENDING_MOVE_IN: { label: "Moving in", tone: "primary" },
  ENDED: { label: "Ended", tone: "neutral" },
  CANCELLED: { label: "Cancelled", tone: "neutral" },
};

/** App view of /account/rentals: each tenancy links to its connected rental record. */
export function RentalsScreen() {
  const [rows, setRows] = useState<UserOccupancy[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const list = await listOccupancies();
      const order = ["ACTIVE", "PENDING_MOVE_IN", "ENDED", "CANCELLED"];
      setRows([...list].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status) || b.createdAt.localeCompare(a.createdAt)));
    } catch (err) {
      setError(errorMessage(err, "Could not load your rentals."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <AppScreen back title="Rentals" subtitle="A complete record of each tenancy, from application to move-out.">
      <div className="space-y-3">
        {loading ? (
          <AppLoading />
        ) : error ? (
          <AppError message={error} onRetry={load} />
        ) : rows.length === 0 ? (
          <AppEmpty icon={<KeyRound />} title="No rentals yet" text="When you sign an agreement, your rental record appears here." action={<AppButton href="/account/rent">Search rooms</AppButton>} />
        ) : (
          rows.map((o) => {
            const chip = OCCUPANCY_CHIP[o.status] ?? { label: o.status, tone: "neutral" as const };
            return (
              <AppCard key={o.id} href={`/account/rentals/${o.id}`}>
                <div className="flex items-start gap-3">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-50 text-primary-700 dark:bg-primary-500/20 dark:text-primary-200">
                    <Home className="h-5 w-5" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-start justify-between gap-2">
                      <div className="truncate text-sm font-bold text-slate-800 dark:text-white">{o.listingName || o.propertyAddress || `Room #${o.roomId}`}</div>
                      <Chip tone={chip.tone} icon={chip.tone === "success"}>
                        {chip.label}
                      </Chip>
                    </div>
                    <div className="mt-0.5 truncate text-xs text-slate-500 dark:text-slate-400">
                      {[o.propertyAddress, o.propertyCity].filter(Boolean).join(", ") || (o.hostName ? `Host: ${o.hostName}` : "")}
                    </div>
                    <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                      {o.moveInDate ? `Move-in ${formatDate(o.moveInDate)}` : "Move-in date to be set"}
                      {o.expectedEndDate ? ` · Ends ${formatDate(o.expectedEndDate)}` : ""}
                    </div>
                  </div>
                </div>
              </AppCard>
            );
          })
        )}
      </div>
    </AppScreen>
  );
}
