"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ClipboardList, FileSignature, Search } from "lucide-react";
import { AppButton, AppCard, AppEmpty, AppError, AppLoading, AppScreen, Chip, PillTabs } from "@/components/app/ui";
import { applicationStage } from "@/lib/app/journey-api";
import type { UserApplication } from "@/lib/types";
import { errorMessage, listRentalApplications } from "@/lib/user-api";
import { formatDate } from "@/lib/utils";

type Filter = "active" | "closed";

/** App view of /account/applications: each application with its stage and next step. */
export function ApplicationsScreen() {
  const [apps, setApps] = useState<UserApplication[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<Filter>("active");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const list = await listRentalApplications();
      setApps([...list].sort((a, b) => (b.updatedAt || b.submittedAt).localeCompare(a.updatedAt || a.submittedAt)));
    } catch (err) {
      setError(errorMessage(err, "Could not load your applications."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const rows = useMemo(() => apps.map((a) => ({ app: a, stage: applicationStage(a) })), [apps]);
  const shown = rows.filter((r) => (filter === "closed" ? r.stage.closed : !r.stage.closed));

  return (
    <AppScreen back title="Applications" subtitle="Rooms you've applied for, and what happens next.">
      <PillTabs
        tabs={[
          { key: "active", label: `In progress (${rows.filter((r) => !r.stage.closed).length})` },
          { key: "closed", label: `Closed (${rows.filter((r) => r.stage.closed).length})` },
        ]}
        value={filter}
        onChange={setFilter}
      />
      <div className="mt-4 space-y-3">
        {loading ? (
          <AppLoading />
        ) : error ? (
          <AppError message={error} onRetry={load} />
        ) : shown.length === 0 ? (
          <AppEmpty
            icon={<ClipboardList />}
            title={filter === "active" ? "No applications in progress" : "No closed applications"}
            text={filter === "active" ? "Find a verified room and apply in a few steps." : undefined}
            action={filter === "active" ? <AppButton href="/account/rent">Search rooms</AppButton> : undefined}
          />
        ) : (
          shown.map(({ app, stage }) => (
            <AppCard key={app.id} className="p-4">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="truncate text-sm font-bold text-slate-800 dark:text-white">{app.listingName || app.listingId}</div>
                  <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                    Applied {formatDate(app.submittedAt)}
                    {app.desiredMoveIn ? ` · Move-in ${formatDate(app.desiredMoveIn)}` : ""}
                  </div>
                </div>
                <Chip tone={stage.tone} icon={stage.tone === "success"}>
                  {stage.label}
                </Chip>
              </div>
              {app.decision === "REJECTED" && app.decisionNote?.trim() && (
                <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">&ldquo;{app.decisionNote.trim()}&rdquo;</p>
              )}
              <div className="mt-3 flex gap-2">
                {stage.key === "sign" && app.agreementId ? (
                  <AppButton tone="accent" className="h-10 text-sm" href={`/account/applications/${app.id}/agreement`}>
                    <FileSignature className="h-4 w-4" /> Review agreement
                  </AppButton>
                ) : stage.key === "offer" || stage.key === "pay" ? (
                  <AppButton tone="accent" className="h-10 text-sm" href="/account/applications?full=1">
                    {stage.key === "offer" ? "Review offer" : "Pay move-in amount"}
                  </AppButton>
                ) : (
                  <AppButton tone="outline" className="h-10 text-sm" href={`/account/rent/${encodeURIComponent(app.listingId)}`}>
                    <Search className="h-4 w-4" /> View room
                  </AppButton>
                )}
              </div>
            </AppCard>
          ))
        )}
      </div>
      {!loading && !error && apps.length > 0 && (
        <Link href="/account/applications?full=1" className="mt-5 block text-center text-xs font-semibold text-primary-700 underline-offset-2 hover:underline dark:text-primary-200">
          Open the full applications page (offers, messages, withdraw)
        </Link>
      )}
    </AppScreen>
  );
}
