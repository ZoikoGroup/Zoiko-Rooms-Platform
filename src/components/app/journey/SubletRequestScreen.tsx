"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Repeat } from "lucide-react";
import { AppButton, AppEmpty, AppError, AppLoading, AppScreen, Notice, SectionTitle } from "@/components/app/ui";
import { AppField, ErrorText, RoomSummary, appInput } from "@/components/app/journey/shared";
import { SUBLET_REASONS, buildSubletReason, subletBlockReason, validateSubletDates } from "@/lib/app/journey-api";
import type { SubletArrangementType, SubletRequest, UserOccupancy } from "@/lib/types";
import { errorMessage, listOccupancies, listSubletRequests, lookupSubletRenter, submitSubletRequest } from "@/lib/user-api";
import { formatDate, todayIsoDate } from "@/lib/utils";
import { cn } from "@/lib/utils";

/** Same three choices as the website's sublet wizard. */
const ARRANGEMENTS: { value: SubletArrangementType; title: string; hint: string; needsSpace: boolean }[] = [
  { value: "ASSIGNMENT_FULL", title: "Full handover", hint: "You move out and they take over the room completely", needsSpace: false },
  { value: "REPLACEMENT_OCCUPANT", title: "Replacement occupant", hint: "They replace you as the occupant", needsSpace: false },
  { value: "ADD_CO_TENANT", title: "Add a co-tenant", hint: "You stay the tenant; they share the room and pay you", needsSpace: true },
];

/**
 * Screen 13 "Request to sublet". Sends the same request as the website's sublet wizard
 * (submitSubletRequest), with the same blocking and date rules. It goes to the landlord
 * or agent for review; it isn't permission yet.
 */
export function SubletRequestScreen({ occupancyId }: { occupancyId?: number }) {
  const router = useRouter();
  const [occs, setOccs] = useState<UserOccupancy[]>([]);
  const [requests, setRequests] = useState<SubletRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [today] = useState(() => todayIsoDate());

  const [rentalId, setRentalId] = useState<number | null>(occupancyId ?? null);
  const [arrangement, setArrangement] = useState<SubletArrangementType>("ASSIGNMENT_FULL");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [reason, setReason] = useState(SUBLET_REASONS[0]);
  const [details, setDetails] = useState("");
  const [named, setNamed] = useState(true);
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [partyId, setPartyId] = useState<number | null>(null);
  const [lookupMsg, setLookupMsg] = useState("");
  const [lookingUp, setLookingUp] = useState(false);
  const [rent, setRent] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const [o, r] = await Promise.all([listOccupancies(), listSubletRequests().catch(() => [])]);
      setOccs(o);
      setRequests(r);
    } catch (err) {
      setLoadError(errorMessage(err, "Could not load your rentals."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const eligible = useMemo(() => occs.filter((o) => !subletBlockReason(o, requests, today)), [occs, requests, today]);
  const chosen = occs.find((o) => o.id === rentalId) ?? (rentalId == null ? eligible[0] : undefined);
  const blocked = chosen ? subletBlockReason(chosen, requests, today) : null;

  // Default dates like the website: from today (or move-in), to the end of the rental.
  useEffect(() => {
    if (!chosen) return;
    setFrom((f) => f || (chosen.moveInDate && chosen.moveInDate > today ? chosen.moveInDate : today));
    setTo((t) => t || chosen.expectedEndDate || "");
  }, [chosen, today]);

  const back = occupancyId ? `/account/rentals/${occupancyId}` : "/account/sublets";
  if (loading) return <AppScreen title="Request to sublet" back={back}><AppLoading /></AppScreen>;
  if (loadError) return <AppScreen title="Request to sublet" back={back}><AppError message={loadError} onRetry={load} /></AppScreen>;
  if (!chosen) {
    return (
      <AppScreen title="Request to sublet" back={back}>
        <AppEmpty icon={<Repeat />} title="No rental can be sublet right now" text="A sublet needs an active rental with at least 30 nights left and no open request." />
      </AppScreen>
    );
  }

  async function lookup() {
    if (!email.trim()) return;
    setLookingUp(true);
    setLookupMsg("");
    try {
      const res = await lookupSubletRenter(email.trim());
      if (res.found && res.partyId) {
        setPartyId(res.partyId);
        if (res.name) setName(res.name);
        setLookupMsg(`Found: ${res.name || "registered renter"} (${res.identityVerified ? "identity verified" : "verification pending"})`);
      } else {
        setPartyId(null);
        setLookupMsg("No account with this email. They can be invited once the request is approved.");
      }
    } catch {
      setPartyId(null);
      setLookupMsg("Couldn't check this email. You can still give their name.");
    } finally {
      setLookingUp(false);
    }
  }

  async function send() {
    if (!chosen) return;
    if (blocked) {
      setError(blocked);
      return;
    }
    const dateError = validateSubletDates(chosen, from, to);
    if (dateError) {
      setError(dateError);
      return;
    }
    if (named && !name.trim()) {
      setError("Please enter the proposed subtenant's name.");
      return;
    }
    const space = ARRANGEMENTS.find((a) => a.value === arrangement);
    if (space?.needsSpace && !chosen.roomHasSpaceForCoTenant) {
      setError("This room is set to one occupant. Ask your host to raise its occupant limit, or choose another option.");
      return;
    }
    const rentNumber = rent ? Number(rent.replace(/[^\d.]/g, "")) : undefined;
    if (rent && (!Number.isFinite(rentNumber) || (rentNumber ?? 0) <= 0)) {
      setError("Enter a valid monthly rent, or leave it empty.");
      return;
    }
    setError("");
    setSending(true);
    try {
      const created = await submitSubletRequest(chosen.id, {
        proposedRenterPartyId: (named && partyId) || 0,
        arrangementType: arrangement,
        proposedMonthlyRent: rentNumber,
        proposedStartDate: from,
        proposedEndDate: to,
        reason: buildSubletReason(reason, details, named ? name : ""),
      });
      router.replace(`/account/sublets?id=${created.id}&sent=1`);
    } catch (err) {
      setError(errorMessage(err, "Could not send your sublet request."));
    } finally {
      setSending(false);
    }
  }

  return (
    <AppScreen
      title="Request to sublet"
      subtitle="Send a sublet request directly to your landlord or agent."
      back={back}
      footer={
        <AppButton tone="accent" onClick={send} busy={sending} disabled={!!blocked}>
          Send request
        </AppButton>
      }
    >
      <div className="space-y-4">
        {occs.length > 1 && !occupancyId ? (
          <AppField label="Rental">
            <select value={chosen.id} onChange={(e) => setRentalId(Number(e.target.value))} className={appInput}>
              {occs.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.listingName || `Room #${o.roomId}`}
                  {subletBlockReason(o, requests, today) ? " (not available)" : ""}
                </option>
              ))}
            </select>
          </AppField>
        ) : null}
        <RoomSummary name={chosen.listingName || `Room #${chosen.roomId}`} place={[chosen.propertyAddress, chosen.propertyCity].filter(Boolean).join(", ")} />
        {blocked && <Notice tone="warning">{blocked}</Notice>}

        <SectionTitle>Requested dates</SectionTitle>
        <div className="grid grid-cols-2 gap-3">
          <AppField label="From">
            <input type="date" value={from} min={chosen.moveInDate ?? undefined} max={chosen.expectedEndDate ?? undefined} onChange={(e) => setFrom(e.target.value)} className={appInput} />
          </AppField>
          <AppField label="To">
            <input type="date" value={to} min={from || undefined} max={chosen.expectedEndDate ?? undefined} onChange={(e) => setTo(e.target.value)} className={appInput} />
          </AppField>
        </div>
        {chosen.expectedEndDate && <p className="-mt-2 text-[11px] text-slate-500">Your rental ends {formatDate(chosen.expectedEndDate)}.</p>}

        <AppField label="Reason for sublet">
          <select value={reason} onChange={(e) => setReason(e.target.value)} className={appInput}>
            {SUBLET_REASONS.map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
        </AppField>

        <fieldset>
          <legend className="mb-1.5 text-xs font-semibold text-slate-700 dark:text-slate-200">How will the room be used?</legend>
          <div className="space-y-2">
            {ARRANGEMENTS.map((a) => {
              const disabled = a.needsSpace && !chosen.roomHasSpaceForCoTenant;
              return (
                <label
                  key={a.value}
                  className={cn(
                    "flex gap-3 rounded-xl border p-3 text-sm",
                    arrangement === a.value ? "border-primary-700 bg-primary-50 dark:bg-primary-500/10" : "border-slate-200 dark:border-white/10",
                    disabled && "opacity-50",
                  )}
                >
                  <input type="radio" name="arrangement" checked={arrangement === a.value} disabled={disabled} onChange={() => setArrangement(a.value)} className="mt-1 accent-primary-700" />
                  <span>
                    <span className="block font-semibold text-slate-800 dark:text-white">{a.title}</span>
                    <span className="text-xs text-slate-500 dark:text-slate-400">
                      {disabled ? "Not available: this room is set to one occupant." : a.hint}
                    </span>
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>

        <SectionTitle>Proposed subtenant</SectionTitle>
        <div className="flex gap-2">
          <button type="button" onClick={() => setNamed(true)} className={cn("flex-1 rounded-xl border px-3 py-2 text-xs font-semibold", named ? "border-primary-700 bg-primary-700 text-white" : "border-slate-200 text-slate-600 dark:border-white/15 dark:text-slate-300")}>
            I have someone in mind
          </button>
          <button type="button" onClick={() => setNamed(false)} className={cn("flex-1 rounded-xl border px-3 py-2 text-xs font-semibold", !named ? "border-primary-700 bg-primary-700 text-white" : "border-slate-200 text-slate-600 dark:border-white/15 dark:text-slate-300")}>
            Permission in principle
          </button>
        </div>
        {named && (
          <>
            <AppField label="Their email (optional)" hint="If they have a Zoiko Rooms account, we link it.">
              <div className="flex gap-2">
                <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} onBlur={lookup} className={appInput} placeholder="name@example.com" />
                <AppButton tone="outline" full={false} className="h-auto px-3 text-xs" onClick={lookup} busy={lookingUp}>
                  Check
                </AppButton>
              </div>
            </AppField>
            {lookupMsg && <p className="-mt-2 text-[11px] text-slate-500">{lookupMsg}</p>}
            <AppField label="Their name">
              <input value={name} onChange={(e) => setName(e.target.value)} className={appInput} />
            </AppField>
          </>
        )}

        <AppField label="Monthly rent they'd pay (optional)" hint="Leave empty if it's the same as your rent.">
          <input inputMode="decimal" value={rent} onChange={(e) => setRent(e.target.value)} className={appInput} />
        </AppField>

        <AppField label="Additional details">
          <textarea rows={4} value={details} onChange={(e) => setDetails(e.target.value)} placeholder="I'll be working in another city for 3 months and would like to sublet my room during this period." className={appInput} />
        </AppField>

        <Notice>Your landlord or agent reviews this request. It isn&apos;t permission until they approve it.</Notice>
        <ErrorText>{error}</ErrorText>
      </div>
    </AppScreen>
  );
}
