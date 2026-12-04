"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Clock, MessageSquare, Plus, Repeat } from "lucide-react";
import { AppButton, AppCard, AppEmpty, AppError, AppLoading, AppScreen, Chip, KeyValues, Notice, SectionTitle, Timeline } from "@/components/app/ui";
import { ErrorText, RoomSummary } from "@/components/app/journey/shared";
import { OPEN_SUBLET_STATUSES, buildSubletTimeline, subletStatus } from "@/lib/app/journey-api";
import type { SubletRequest } from "@/lib/types";
import { errorMessage, listSubletRequests, withdrawSubletRequest } from "@/lib/user-api";
import { formatDate, formatDateTime } from "@/lib/utils";

/**
 * /account/sublets in app view: the list of sublet requests, and screen 14 "Sublet
 * request" status for one (?id=). Answering a request for more information and
 * documents stay on the website's full page (?full=1).
 */
export function SubletsScreen({ selectedId, justSent }: { selectedId?: number; justSent?: boolean }) {
  const router = useRouter();
  const [items, setItems] = useState<SubletRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmWithdraw, setConfirmWithdraw] = useState(false);
  const [actionError, setActionError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const list = await listSubletRequests();
      setItems([...list].sort((a, b) => b.createdAt.localeCompare(a.createdAt)));
    } catch (err) {
      setError(errorMessage(err, "Could not load your sublet requests."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const selected = selectedId ? items.find((r) => r.id === selectedId) : undefined;

  // ---------------------------------------------------------------- detail
  if (selectedId) {
    if (loading) return <AppScreen title="Sublet request" back="/account/sublets"><AppLoading /></AppScreen>;
    if (error || !selected) return <AppScreen title="Sublet request" back="/account/sublets"><AppError message={error || "Request not found."} onRetry={load} /></AppScreen>;
    const st = subletStatus(selected.status);
    const open = OPEN_SUBLET_STATUSES.includes(selected.status);

    async function withdraw() {
      if (!selected) return;
      setBusy(true);
      setActionError("");
      try {
        const updated = await withdrawSubletRequest(selected.id);
        setItems((list) => list.map((r) => (r.id === updated.id ? updated : r)));
        setConfirmWithdraw(false);
      } catch (err) {
        setActionError(errorMessage(err, "Could not withdraw this request."));
      } finally {
        setBusy(false);
      }
    }

    return (
      <AppScreen
        title="Sublet request"
        back="/account/sublets"
        footer={
          <AppButton tone="outline" href="/account/messages">
            <MessageSquare className="h-4 w-4" /> View messages
          </AppButton>
        }
      >
        <RoomSummary name={selected.listingName || `Request #${selected.id}`} place={selected.listingCity} />
        <div className="mt-3 space-y-3">
          {justSent && <Notice tone="success">Request sent to your landlord or agent. This isn&apos;t permission yet.</Notice>}
          {(selected.status === "pending_admin_review" || selected.status === "pending_verification" || selected.status === "tenant_response_submitted") && (
            <Notice tone="warning" icon={<Clock />} title="Under review">
              Your request has been sent to the landlord. You&apos;ll be notified once they respond.
            </Notice>
          )}
          {selected.status === "more_information_requested" && (
            <Notice tone="warning" title="More information requested">
              {selected.infoRequestNote || "Your landlord asked for more information."}{" "}
              <Link href={`/account/sublets?full=1`} className="font-semibold underline">
                Respond
              </Link>
            </Notice>
          )}
          {selected.status === "approved" && (
            <Notice tone="success" title="Approved">
              {selected.approvalConditionList.length ? `Conditions: ${selected.approvalConditionList.join("; ")}` : "Your landlord approved this sublet."}
            </Notice>
          )}
          {selected.status === "rejected" && <Notice title="Not approved">{selected.adminNotes || "Your landlord didn't approve this request."}</Notice>}
        </div>

        <div className="mt-3 flex items-center justify-between">
          <span className="text-xs text-slate-500">Status</span>
          <Chip tone={st.tone} icon={st.tone === "success"}>
            {st.label}
          </Chip>
        </div>
        {(selected.proposedStartDate || selected.proposedEndDate) && (
          <>
            <SectionTitle>Requested dates</SectionTitle>
            <p className="text-sm font-semibold text-slate-800 dark:text-white">{datesLabel(selected.proposedStartDate, selected.proposedEndDate)}</p>
          </>
        )}
        {selected.reason && (
          <>
            <SectionTitle>Reason</SectionTitle>
            <p className="text-sm text-slate-700 dark:text-slate-200">{selected.reason}</p>
          </>
        )}
        {(selected.proposedRenterName || selected.proposedMonthlyRent) && (
          <div className="mt-3">
            <KeyValues
              rows={[
                ...(selected.proposedRenterName ? [{ label: "Subtenant", value: selected.proposedRenterName }] : []),
                ...(selected.proposedMonthlyRent ? [{ label: "Proposed rent", value: String(selected.proposedMonthlyRent) }] : []),
              ]}
            />
          </div>
        )}
        <SectionTitle>Progress</SectionTitle>
        <Timeline
          items={buildSubletTimeline(selected).map((t) => ({
            title: t.title,
            date: t.date ? formatDateTime(t.date) : t.state === "current" ? "Landlord is reviewing" : t.state === "todo" ? "You'll be notified" : undefined,
            state: t.state,
          }))}
        />
        {open && (
          <div className="mt-5">
            {confirmWithdraw ? (
              <div className="space-y-2 rounded-2xl border border-slate-200 p-3 dark:border-white/10">
                <p className="text-sm text-slate-700 dark:text-slate-200">Withdraw this sublet request? Any decision already made won&apos;t be deleted.</p>
                <div className="flex gap-2">
                  <AppButton tone="outline" className="h-10" onClick={() => setConfirmWithdraw(false)}>
                    Keep it
                  </AppButton>
                  <AppButton tone="accent" className="h-10" onClick={withdraw} busy={busy}>
                    Withdraw
                  </AppButton>
                </div>
              </div>
            ) : (
              <button type="button" onClick={() => setConfirmWithdraw(true)} className="w-full py-2 text-sm font-semibold text-accent-600">
                Withdraw request
              </button>
            )}
            <ErrorText>{actionError}</ErrorText>
          </div>
        )}
      </AppScreen>
    );
  }

  // ------------------------------------------------------------------ list
  return (
    <AppScreen
      title="Sublet requests"
      subtitle="Ask your landlord or agent before subletting your room."
      back
      footer={
        <AppButton tone="accent" onClick={() => router.push("/account/sublets/new")}>
          <Plus className="h-4 w-4" /> Request to sublet
        </AppButton>
      }
    >
      <div className="space-y-3">
        {loading ? (
          <AppLoading />
        ) : error ? (
          <AppError message={error} onRetry={load} />
        ) : items.length === 0 ? (
          <AppEmpty icon={<Repeat />} title="No sublet requests" text="If you need to be away, you can ask to sublet your room." />
        ) : (
          items.map((r) => {
            const st = subletStatus(r.status);
            return (
              <AppCard key={r.id} href={`/account/sublets?id=${r.id}`}>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-bold text-slate-800 dark:text-white">{r.listingName || `Request #${r.id}`}</div>
                    <div className="text-xs text-slate-500 dark:text-slate-400">
                      {r.proposedStartDate || r.proposedEndDate ? datesLabel(r.proposedStartDate, r.proposedEndDate) : "No dates given"}
                    </div>
                  </div>
                  <Chip tone={st.tone} icon={st.tone === "success"}>
                    {st.label}
                  </Chip>
                </div>
              </AppCard>
            );
          })
        )}
      </div>
      <Link href="/account/sublets?full=1" className="mt-5 block text-center text-xs font-semibold text-primary-700 dark:text-primary-200">
        Open the full sublets page (drafts, documents, shared rooms)
      </Link>
    </AppScreen>
  );
}

/** "1 Oct 2025 → 31 Dec 2025"; an open end reads "from 1 Oct 2025" / "until 31 Dec 2025". */
function datesLabel(start: string | null, end: string | null) {
  if (start && end) return `${formatDate(start)} → ${formatDate(end)}`;
  if (start) return `From ${formatDate(start)}`;
  return end ? `Until ${formatDate(end)}` : "";
}
