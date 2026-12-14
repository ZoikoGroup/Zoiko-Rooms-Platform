"use client";

import { useCallback, useEffect, useState } from "react";
import { Loader2, Mail, Printer, RefreshCw } from "lucide-react";
import { CARD_ACTION_CLASS, ExternalRoomCard } from "@/components/user/ExternalRoomCard";
import {
  checkInterestLocation,
  listInterests,
  recheckInterestWithSource,
  lookUpInterestOwner,
  markUnreachable,
  ownerStatusText,
  prepareOwnerLetter,
  previewInterestInvitation,
  previewOwnerLetter,
  previewUnreachable,
  editInterestProviderEmail,
  sendInterestInvitation,
  type InterestEntry,
  type InterestStage,
  type InvitationPreview,
  type OwnerLetter,
  type AvailabilityAnswer,
  type LocationAnswer,
  type LocationVerdict,
  type OwnerLookupInfo,
  type SourcingSummary,
  type UnreachablePreview,
} from "@/lib/external-rooms-admin";

function Field({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <div className="min-w-0">
      <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{label}</dt>
      <dd className="truncate text-xs text-slate-700 dark:text-slate-200" title={value ?? undefined}>
        {value || <span className="text-slate-400">Not stored</span>}
      </dd>
    </div>
  );
}
const NO_LOOKUP: OwnerLookupInfo = { enabled: false, used: 0, cap: 0 };

const STAGE_TEXT: Record<InterestStage, string> = {
  WAITING_SIGNUP: "Left details, not signed up yet",
  SIGNED_UP: "Signed up, has not sent a request yet",
  REQUESTED: "Asked Zoiko Rooms to contact the provider",
};

const STAGE_CLASS: Record<InterestStage, string> = {
  WAITING_SIGNUP: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
  SIGNED_UP: "bg-[#EEF3FF] text-[#1D3F8F] dark:bg-blue-950/40 dark:text-blue-300",
  REQUESTED: "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300",
};

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);

/** Opens the letter in its own window, laid out for a printer, and starts printing. Returns false if the browser
 *  blocked the window. */
export function printLetter(letter: OwnerLetter, today = new Date()): boolean {
  const w = window.open("", "_blank", "width=820,height=1000");
  if (!w) return false;
  const date = today.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
  w.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>Letter to ${esc(letter.addressee[0] ?? "owner")}</title>
<style>body{font:14px/1.55 Georgia,serif;color:#111;margin:48px 64px;max-width:640px}p{margin:0 0 12px}.addr p{margin:0}
h1{font:bold 18px Arial,sans-serif;color:#0E2F73;margin:24px 0 12px}.link{word-break:break-all;font-family:monospace;font-size:12px}
.foot{margin-top:28px;font-size:12px;color:#444}</style></head><body>
<div class="addr">${letter.addressee.map((l) => `<p>${esc(l)}</p>`).join("")}</div><p style="margin-top:20px">${esc(date)}</p>
<p>${esc(letter.salutation)}</p><h1>${esc(letter.heading)}</h1>
${letter.bodyLines.map((l) => `<p>${esc(l)}</p>`).join("")}
<p>${esc(letter.linkLabel)}</p><p class="link">${esc(letter.linkUrl)}</p>
<p class="foot">${esc(letter.sender)} · ${esc(letter.templateVersion)}</p></body></html>`);
  w.document.close();
  w.focus();
  w.print();
  return true;
}

const LOCATION_STYLE: Record<LocationVerdict, string> = {
  GENUINE: "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300",
  NOT_GENUINE: "bg-red-50 text-red-800 dark:bg-red-950/40 dark:text-red-300",
  ADDRESS_FOUND: "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300",
  CANNOT_CONFIRM: "bg-amber-50 text-amber-900 dark:bg-amber-950/30 dark:text-amber-200",
  NOT_CHECKED: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
};

const LOCATION_LABEL: Record<LocationVerdict, string> = {
  GENUINE: "Location genuine",
  NOT_GENUINE: "Location not genuine",
  ADDRESS_FOUND: "Address found, not confirmed",
  CANNOT_CONFIRM: "Cannot confirm location",
  NOT_CHECKED: "Location not checked",
};

const AVAILABILITY_LABEL: Record<AvailabilityAnswer["state"], string> = {
  CONFIRMED_BY_OWNER: "Owner confirmed available",
  ADVERTISED: "Advertised, not confirmed",
  UNAVAILABLE: "No longer available",
  UNKNOWN: "Availability unknown",
};

const AVAILABILITY_STYLE: Record<AvailabilityAnswer["state"], string> = {
  CONFIRMED_BY_OWNER: "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300",
  ADVERTISED: "bg-amber-50 text-amber-900 dark:bg-amber-950/30 dark:text-amber-200",
  UNAVAILABLE: "bg-red-50 text-red-800 dark:bg-red-950/40 dark:text-red-300",
  UNKNOWN: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
};

/** Whether the room is available for rent. An "active" source listing is only an advert; only the owner can confirm. */
function AvailabilityLine({ entry, info, onInfo, onChanged, providerCanBeEmailed = false }: {
  entry: InterestEntry; info: OwnerLookupInfo; onInfo: (i: OwnerLookupInfo) => void; onChanged: () => void;
  /** The source gave a contact we can email: the provider can say whether the room is free, so asking the source
   *  (a RentCast request) is tucked away instead of offered. */
  providerCanBeEmailed?: boolean;
}) {
  const [askSource, setAskSource] = useState(!providerCanBeEmailed);
  const [shown, setShown] = useState<{ answer: AvailabilityAnswer; note: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const a = shown?.answer ?? entry.availability;
  async function recheck() {
    setBusy(true);
    setError("");
    try {
      const r = await recheckInterestWithSource(entry.key);
      setShown({ answer: r.recheck.availability, note: r.recheck.text });
      onInfo(r.info);
      if (r.recheck.status === "INACTIVE" || r.recheck.status === "NOT_FOUND" || r.recheck.status === "ACTIVE") onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-700 dark:bg-slate-900" aria-label="Availability">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-bold text-slate-800 dark:text-slate-100">Is the room available for rent?</p>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${AVAILABILITY_STYLE[a.state]}`}>{AVAILABILITY_LABEL[a.state]}</span>
      </div>
      <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">{a.text}</p>
      {shown && shown.note !== a.text && (
        <p role="status" className="mt-1 text-xs font-semibold text-slate-700 dark:text-slate-200">{shown.note}</p>
      )}
      {a.state !== "UNAVAILABLE" && providerCanBeEmailed && !askSource && (
        <p className="mt-2 text-[11px] text-slate-600 dark:text-slate-300">
          The invitation to the provider asks whether the room is still free, so no source request is needed.{" "}
          <button
            type="button"
            onClick={() => setAskSource(true)}
            className="font-bold text-[#0E2F73] underline dark:text-blue-300"
          >
            Check with the source anyway (uses 1 request)
          </button>
        </p>
      )}
      {a.state !== "UNAVAILABLE" && askSource && (
        <button
          type="button"
          onClick={recheck}
          disabled={busy || !entry.room.sourceId || entry.room.sourceId !== "rentcast"}
          title="Asks the source about this one room. Uses one request."
          className="mt-2 inline-flex items-center gap-1.5 rounded-xl border border-[#0E2F73] px-4 py-2 text-xs font-bold text-[#0E2F73] hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-blue-300 dark:text-blue-300 dark:hover:bg-slate-800"
        >
          {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          Recheck with source (uses 1 request)
        </button>
      )}
      {a.state !== "UNAVAILABLE" && askSource && (
        <p className="mt-1 text-[11px] text-slate-500">
          This can show a room has been taken down. It cannot confirm a room is available: only the owner can.
          {info.enabled ? ` This month: ${info.used} of ${info.cap || "no limit"}.` : ""}
        </p>
      )}
      {error && <p role="alert" className="mt-1 text-xs text-red-600">{error}</p>}
    </div>
  );
}

/** Whether the room's location is genuine, in plain words, with a button to run the map check. */
function LocationLine({ entry, onChanged, onAnswer }: { entry: InterestEntry; onChanged: () => void; onAnswer: (a: LocationAnswer) => void }) {
  const [answer, setAnswer] = useState<LocationAnswer>(entry.location);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run() {
    setBusy(true);
    setError("");
    try {
      const result = await checkInterestLocation(entry.key);
      setAnswer(result);
      onAnswer(result); // the badge on the row follows, even when the answer could not be saved
      onChanged(); // refresh the list so the badge on the row shows the new answer
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-700 dark:bg-slate-900" aria-label="Location check">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-bold text-slate-800 dark:text-slate-100">Is the location genuine?</p>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${LOCATION_STYLE[answer.verdict]}`}>{LOCATION_LABEL[answer.verdict]}</span>
      </div>
      <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">{answer.text}</p>
      {!answer.saved && answer.verdict !== "NOT_CHECKED" && (
        <p className="mt-1 text-[11px] text-slate-500">Not saved: the customer has not signed up yet.</p>
      )}
      <button
        type="button"
        onClick={run}
        disabled={busy}
        className="mt-2 inline-flex items-center gap-1.5 rounded-xl bg-[#0E2F73] px-4 py-2 text-xs font-bold text-white hover:bg-[#0B2560] disabled:cursor-not-allowed disabled:opacity-50"
      >
        {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
        {answer.verdict === "NOT_CHECKED" ? "Check location (uses 1 map request)" : "Check again (uses 1 map request)"}
      </button>
      {error && <p role="alert" className="mt-1 text-xs text-red-600">{error}</p>}
    </div>
  );
}

/** ZR-EXT-OC-002 D02-02: a room with no lawful provider contact is UNRESOLVED. Say so, say why, say what happens next. */
function ContactNotice({ entry }: { entry: InterestEntry }) {
  const c = entry.contact;
  if (c.state === "CONTACT_AVAILABLE") return null;
  return (
    <div role="note" aria-label="Contact status" className="rounded-2xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
      <p className="font-bold">{c.state === "CONTACT_BLOCKED" ? "Contact blocked" : "No lawful provider contact (unresolved)"}</p>
      {c.reasonText && <p className="mt-1">{c.reasonText}</p>}
      {c.nextStep && <p className="mt-1">{c.nextStep}</p>}
    </div>
  );
}

function SourcingPanel({ sourcing }: { sourcing: SourcingSummary }) {
  const { queue, coverage } = sourcing;
  if (coverage.distinctRooms === 0) return null;
  return (
    <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-700" aria-label="Provider sourcing">
      <p className="text-sm font-bold text-slate-800 dark:text-slate-100">Provider contact coverage</p>
      <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-slate-600 sm:grid-cols-5 dark:text-slate-300">
        <div><dt className="text-slate-500">Rooms asked about</dt><dd className="font-bold">{coverage.distinctRooms}</dd></div>
        <div><dt className="text-slate-500">Source gave a contact</dt><dd className="font-bold">{coverage.rawSourceContact}</dd></div>
        <div><dt className="text-slate-500">Reachable by email</dt><dd className="font-bold">{coverage.reachableEmailContact}</dd></div>
        <div><dt className="text-slate-500">Lawfully usable now</dt><dd className="font-bold">{coverage.legallyUsableContact}</dd></div>
        <div><dt className="text-slate-500">Unresolved</dt><dd className="font-bold">{coverage.unresolved}</dd></div>
      </dl>
      {queue.length > 0 && (
        <div className="mt-3">
          <p className="text-xs font-bold text-slate-700 dark:text-slate-200">Rooms needing partner sourcing (most asked about first)</p>
          <ul className="mt-1 space-y-1 text-xs text-slate-600 dark:text-slate-300">
            {queue.slice(0, 10).map((q) => (
              <li key={q.roomKey}>
                {q.area ?? "Unknown area"} · {q.roomType ?? "room"} · {q.interested} customer{q.interested === 1 ? "" : "s"}
                {q.waitingSignup > 0 ? ` (${q.waitingSignup} not signed up yet)` : ""}
              </li>
            ))}
          </ul>
          <p className="mt-1 text-[11px] text-slate-500">Nothing is sent for these rooms and no contact is guessed.</p>
        </div>
      )}
    </div>
  );
}

function OwnerBlock({ entry, info, status, looking, onLookup }: {
  entry: InterestEntry; info: OwnerLookupInfo; status: string; looking: boolean; onLookup: () => void;
}) {
  const o = entry.owner.owner;
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-700 dark:bg-slate-900" aria-label="Owner">
      <p className="text-xs font-bold text-slate-800 dark:text-slate-100">Owner (admin only)</p>
      {looking && (
        <p role="status" className="mt-1 flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Looking up the owner...
        </p>
      )}
      {o ? (
        <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-2" aria-label="Owner details">
          <Field label="Owner" value={o.names.length ? o.names.join(", ") : null} />
          <Field label="Owner type" value={o.ownerType} />
          <Field label="Owner mailing address" value={o.mailingAddress} />
          <Field label="Owner occupied" value={o.ownerOccupied == null ? null : o.ownerOccupied ? "Yes" : "No"} />
        </dl>
      ) : (
        !looking && (
          <p className="mt-1 text-xs text-slate-500">
            {status || (entry.owner.checked ? "No owner on record for this address." : "The owner has not been looked up yet.")}
          </p>
        )
      )}
      {!entry.owner.checked && !o && (
        <div className="mt-2">
          <button
            type="button"
            onClick={onLookup}
            disabled={looking || !info.enabled || !entry.room.exactAddress}
            title={info.enabled ? "Uses one RentCast request" : "Owner lookup is switched off"}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#0E2F73] px-4 py-2 text-xs font-bold text-white hover:bg-[#0B2560] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {looking && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Look up owner (uses 1 request)
          </button>
          <p className="mt-1 text-[11px] text-slate-500">
            {!info.enabled
              ? "Owner lookup is switched off (RENTCAST_OWNER_LOOKUP_ENABLED), so nothing can be requested."
              : !entry.room.exactAddress
                ? "This room has no street address to look up."
                : `This month: ${info.used} of ${info.cap || "no limit"}. A found owner, or "no owner on record", is saved so it is never requested twice.`}
          </p>
        </div>
      )}
    </div>
  );
}
function EmailInvite({ entry, onChanged }: { entry: InterestEntry; onChanged: () => void }) {
  const [preview, setPreview] = useState<InvitationPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const to = entry.emailInvite.to;

  async function saveEmail() {
    setBusy(true);
    setError("");
    try {
      await editInterestProviderEmail(entry.key, draft.trim());
      setEditing(false);
      setPreview(null);
      setNote("The invitation address was updated. Nothing was sent.");
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function review() {
    setBusy(true);
    setError("");
    try {
      setPreview(await previewInterestInvitation(entry.key));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    setBusy(true);
    setError("");
    try {
      await sendInterestInvitation(entry.key);
      setNote(`Invitation emailed to ${preview?.to ?? to}.`);
      setPreview(null);
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-700 dark:bg-slate-900" aria-label="Email invitation">
      <p className="text-xs font-bold text-slate-800 dark:text-slate-100">Invite by email</p>
      {editing ? (
        <form
          className="mt-2 flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void saveEmail();
          }}
        >
          <input
            type="email"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            aria-label="Invitation email address"
            required
            autoFocus
            className="min-w-[14rem] flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
          />
          <button type="submit" disabled={busy || !draft.trim()} className={CARD_ACTION_CLASS}>
            {busy ? "Saving..." : "Save address"}
          </button>
          <button type="button" onClick={() => setEditing(false)} disabled={busy} className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-bold text-slate-600 dark:border-slate-700 dark:text-slate-300">
            Cancel
          </button>
        </form>
      ) : (
        <div className="mt-1 flex flex-wrap items-center gap-2">
          {to ? (
            <p className="text-xs text-slate-600 dark:text-slate-300">
              Goes to the listing contact the source gave: <strong>{to}</strong>.
            </p>
          ) : (
            <p className="text-xs text-slate-500">The source gave no email for this room, so nothing can be emailed.</p>
          )}
          <button
            type="button"
            onClick={() => {
              setDraft(to ?? "");
              setEditing(true);
              setNote("");
            }}
            className="text-xs font-bold text-[#0E2F73] underline dark:text-blue-300"
          >
            Edit address
          </button>
        </div>
      )}
      {!entry.emailInvite.canSend && entry.emailInvite.blockedReasons.length > 0 && (
        <p className="mt-1 text-xs text-slate-500" aria-label="Why an email cannot be sent">
          Cannot send: {entry.emailInvite.blockedReasons.join("; ")}.
        </p>
      )}
      {note && (
        <p role="status" className="mt-1 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
          {note}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-1 text-xs text-red-600">
          {error}
        </p>
      )}
      {preview ? (
        <div className="mt-2 rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
          <p className="text-sm font-bold text-slate-900 dark:text-white">{preview.subject}</p>
          <p className="mt-1 text-sm font-semibold text-[#0E2F73] dark:text-blue-300">{preview.heading}</p>
          {preview.bodyLines.map((line, i) => (
            <p key={i} className="mt-1.5 text-xs text-slate-700 dark:text-slate-300">
              {line}
            </p>
          ))}
          <div className="mt-3 flex gap-2">
            <button type="button" onClick={send} disabled={busy || !preview.canSend} className={CARD_ACTION_CLASS}>
              {busy ? "Sending..." : "Confirm and send email invitation"}
            </button>
            <button type="button" onClick={() => setPreview(null)} disabled={busy} className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-bold text-slate-600 dark:border-slate-700 dark:text-slate-300">
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          onClick={review}
          disabled={busy || !entry.emailInvite.canSend}
          className={`${CARD_ACTION_CLASS} mt-2 inline-flex items-center gap-1.5`}
        >
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Mail className="h-3.5 w-3.5" />}
          Review &amp; send email invitation
        </button>
      )}
    </div>
  );
}

function LetterInvite({ entry, onChanged }: { entry: InterestEntry; onChanged: () => void }) {
  const [preview, setPreview] = useState<OwnerLetter | null>(null);
  const [prepared, setPrepared] = useState<OwnerLetter | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [blocked, setBlocked] = useState("");

  async function review() {
    setBusy(true);
    setError("");
    try {
      const p = await previewOwnerLetter(entry.key);
      setPreview(p.letter);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function prepare() {
    setBusy(true);
    setError("");
    try {
      const done = await prepareOwnerLetter(entry.key);
      setPrepared(done.letter);
      setPreview(null);
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function print(letter: OwnerLetter) {
    setBlocked(printLetter(letter) ? "" : "Your browser blocked the print window. Allow pop-ups for this site and try again.");
  }

  const shown = prepared ?? preview;
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-700 dark:bg-slate-900" aria-label="Letter to the owner">
      <p className="text-xs font-bold text-slate-800 dark:text-slate-100">Invite the owner by letter</p>
      <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
        RentCast gives the owner&apos;s name and mailing address but no email or phone, so the owner is reached by a posted
        letter. Staff print it and post it. It carries the owner&apos;s own link, and an opt-out that is honoured.
      </p>
      {!entry.letter.canPrepare && !prepared && entry.letter.blockedReasons.length > 0 && (
        <p className="mt-1 text-xs text-slate-500" aria-label="Why a letter cannot be prepared">
          Cannot prepare a letter: {entry.letter.blockedReasons.join("; ")}.
        </p>
      )}
      {error && (
        <p role="alert" className="mt-1 text-xs text-red-600">
          {error}
        </p>
      )}
      {blocked && (
        <p role="alert" className="mt-1 text-xs text-red-600">
          {blocked}
        </p>
      )}
      {shown && (
        <div className="mt-2 rounded-xl bg-slate-50 p-3 text-xs text-slate-700 dark:bg-slate-800/60 dark:text-slate-300" aria-label="Letter">
          <div>{shown.addressee.map((l, i) => <p key={i}>{l}</p>)}</div>
          <p className="mt-2">{shown.salutation}</p>
          <p className="mt-1 text-sm font-semibold text-[#0E2F73] dark:text-blue-300">{shown.heading}</p>
          {shown.bodyLines.map((line, i) => (
            <p key={i} className="mt-1.5">
              {line}
            </p>
          ))}
          <p className="mt-1.5 break-all font-mono text-[11px]">
            {shown.linkLabel} {shown.linkUrl}
          </p>
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-2">
        {prepared ? (
          <>
            <p role="status" className="w-full text-xs font-semibold text-emerald-700 dark:text-emerald-400">
              Letter prepared and recorded. Print it now: it will not be prepared again.
            </p>
            <button type="button" onClick={() => print(prepared)} className={`${CARD_ACTION_CLASS} inline-flex items-center gap-1.5`}>
              <Printer className="h-3.5 w-3.5" /> Print letter
            </button>
          </>
        ) : preview ? (
          <>
            <button type="button" onClick={prepare} disabled={busy} className={CARD_ACTION_CLASS}>
              {busy ? "Preparing..." : "Confirm and prepare letter"}
            </button>
            <button type="button" onClick={() => setPreview(null)} disabled={busy} className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-bold text-slate-600 dark:border-slate-700 dark:text-slate-300">
              Cancel
            </button>
          </>
        ) : (
          <button type="button" onClick={review} disabled={busy || !entry.letter.canPrepare} className={`${CARD_ACTION_CLASS} inline-flex items-center gap-1.5`}>
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Printer className="h-3.5 w-3.5" />}
            Review letter
          </button>
        )}
      </div>
    </div>
  );
}

/** When nobody can be reached about the room (no agent email, no owner to write to), the customer should not be left
 *  waiting: tell them, with ways forward. The admin reads the message first. */
function UnreachableBlock({ entry, onChanged }: { entry: InterestEntry; onChanged: () => void }) {
  const [preview, setPreview] = useState<UnreachablePreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  async function review() {
    setBusy(true);
    setError("");
    try {
      setPreview(await previewUnreachable(entry.key));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    setBusy(true);
    setError("");
    try {
      const done = await markUnreachable(entry.key);
      setNote(`Marked as cannot be reached. ${done.to ?? "The customer"} was told.`);
      setPreview(null);
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (entry.outcome) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-700 dark:bg-slate-900" aria-label="Cannot be reached">
        <p className="text-xs font-semibold text-slate-700 dark:text-slate-200">
          Marked as cannot be reached. The customer was told on {entry.outcome.notifiedAt?.slice(0, 10) ?? entry.outcome.decidedAt.slice(0, 10)}.
        </p>
      </div>
    );
  }
  const blocked = entry.unreachableBlockedReasons;
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-700 dark:bg-slate-900" aria-label="Cannot be reached">
      <p className="text-xs font-bold text-slate-800 dark:text-slate-100">If nobody can be reached about this room</p>
      <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
        Don&apos;t leave the customer waiting. Tell them we don&apos;t have contact details for the owner yet (or that the
        room is no longer available), that nothing about them was shared, and where to find other rooms. Nothing is sent
        to anyone else.
      </p>
      {blocked.length > 0 && (
        <p className="mt-1 text-xs text-slate-500" aria-label="Why this cannot be marked">
          Cannot mark it now: {blocked.join("; ")}.
        </p>
      )}
      {note && (
        <p role="status" className="mt-1 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
          {note}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-1 text-xs text-red-600">
          {error}
        </p>
      )}
      {preview ? (
        <div className="mt-2 rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
          <p className="text-[11px] font-bold text-slate-500">To {preview.to ?? "no email"}</p>
          <p className="mt-1 text-sm font-bold text-slate-900 dark:text-white">{preview.subject}</p>
          <p className="mt-1 text-sm font-semibold text-[#0E2F73] dark:text-blue-300">{preview.heading}</p>
          {preview.bodyLines.map((line, i) => (
            <p key={i} className="mt-1.5 text-xs text-slate-700 dark:text-slate-300">
              {line}
            </p>
          ))}
          <p className="mt-2 inline-block rounded-lg bg-[#0E2F73] px-3 py-1.5 text-xs font-bold text-white">{preview.ctaLabel}</p>
          <div className="mt-3 flex gap-2">
            <button type="button" onClick={send} disabled={busy || !preview.canSend} className={CARD_ACTION_CLASS}>
              {busy ? "Sending..." : "Confirm: cannot be reached, tell the customer"}
            </button>
            <button type="button" onClick={() => setPreview(null)} disabled={busy} className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-bold text-slate-600 dark:border-slate-700 dark:text-slate-300">
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <button type="button" onClick={review} disabled={busy || blocked.length > 0} className={`${CARD_ACTION_CLASS} mt-2 inline-flex items-center gap-1.5`}>
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Mail className="h-3.5 w-3.5" />}
          Review message to the customer
        </button>
      )}
    </div>
  );
}
/** The opened entry: what we hold about the room (free to read), the owner (looked up only when the admin clicks the
 *  button: one request), and the two ways to invite the owner. */
function OpenedEntry({ entry, info, onInfo, onChanged, onLocation }: {
  entry: InterestEntry; info: OwnerLookupInfo; onInfo: (i: OwnerLookupInfo) => void; onChanged: () => void;
  onLocation: (a: LocationAnswer) => void;
}) {
  const [looking, setLooking] = useState(false);
  const [status, setStatus] = useState("");
  // When the source gave a contact we are allowed to email, the invitation is the way to reach the provider and
  // the provider can say whether the room is free. The steps that spend RentCast requests (owner lookup, a posted
  // letter) are only needed when nobody can be emailed, so they sit behind "More options".
  const emailReady = entry.emailInvite.canSend && Boolean(entry.emailInvite.to);
  const [more, setMore] = useState(false);

  async function lookUp() {
    setLooking(true);
    setStatus("");
    try {
      const r = await lookUpInterestOwner(entry.key);
      setStatus(`${ownerStatusText(r.status, r.reasons)} ${r.requestMade ? "One request was made." : "No request was made."}`);
      onInfo(r.info);
      onChanged(); // the invitation options below depend on what was found
    } catch (err) {
      setStatus((err as Error).message);
    } finally {
      setLooking(false);
    }
  }

  const room = entry.room;
  const checks: { label: string; value: string; tone: string }[] = [
    { label: "Location", value: LOCATION_LABEL[entry.location.verdict], tone: LOCATION_STYLE[entry.location.verdict] },
    { label: "Availability", value: AVAILABILITY_LABEL[entry.availability.state], tone: AVAILABILITY_STYLE[entry.availability.state] },
    {
      label: "Provider contact",
      value: entry.contact.state === "CONTACT_AVAILABLE" ? "Available" : entry.contact.state === "CONTACT_BLOCKED" ? "Blocked" : "Unresolved",
      tone: entry.contact.state === "CONTACT_AVAILABLE"
        ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300"
        : "bg-amber-50 text-amber-900 dark:bg-amber-950/30 dark:text-amber-200",
    },
    {
      label: "Owner",
      value: entry.owner.owner ? "On record" : entry.owner.checked ? "None on record" : "Not looked up",
      tone: entry.owner.owner
        ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300"
        : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
    },
  ];
  const heading = "text-[11px] font-extrabold uppercase tracking-wider text-[#0E2F73] dark:text-blue-300";
  return (
    <div className="mt-4 space-y-4 border-t border-slate-200 pt-4 dark:border-slate-700">
      <ul aria-label="Status of this request" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {checks.map((k) => (
          <li key={k.label} className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-700">
            <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{k.label}</p>
            <span className={`mt-1 inline-block rounded-full px-2 py-0.5 text-[11px] font-bold ${k.tone}`}>{k.value}</span>
          </li>
        ))}
      </ul>
      <div className="grid grid-cols-1 gap-5 2xl:grid-cols-2">
        <section className="space-y-3" aria-label="Check the room">
          <h4 className={heading}>1 · Check the room</h4>
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-700 dark:bg-slate-900">
            <p className="text-xs font-bold text-slate-800 dark:text-slate-100">The room ({room.sourceId}) · admin only</p>
            <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-2">
              <Field label="Exact address" value={room.exactAddress} />
              <Field label="Provider" value={room.providerName} />
              <Field label="Provider contact" value={room.providerContact} />
              <Field label="Source link" value={room.sourceUrl} />
            </dl>
          </div>
          <LocationLine entry={entry} onChanged={onChanged} onAnswer={onLocation} />
          <AvailabilityLine entry={entry} info={info} onInfo={onInfo} onChanged={onChanged} providerCanBeEmailed={emailReady} />
        </section>
        <section className="space-y-3" aria-label="Reach the provider">
          <h4 className={heading}>2 · Reach the provider</h4>
          <ContactNotice entry={entry} />
          {emailReady ? (
            <>
              <EmailInvite entry={entry} onChanged={onChanged} />
              <div>
                <button
                  type="button"
                  onClick={() => setMore((v) => !v)}
                  aria-expanded={more}
                  className="text-xs font-bold text-[#0E2F73] underline dark:text-blue-300"
                >
                  {more ? "Hide more options" : "More options"}
                </button>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  Look up the owner (uses RentCast requests), a posted letter, or telling the customer. Not needed while the
                  provider can be emailed.
                </p>
              </div>
              {more && (
                <div className="space-y-3" aria-label="More options">
                  <OwnerBlock entry={entry} info={info} status={status} looking={looking} onLookup={lookUp} />
                  <LetterInvite entry={entry} onChanged={onChanged} />
                  <UnreachableBlock entry={entry} onChanged={onChanged} />
                </div>
              )}
            </>
          ) : (
            <>
              <OwnerBlock entry={entry} info={info} status={status} looking={looking} onLookup={lookUp} />
              <EmailInvite entry={entry} onChanged={onChanged} />
              <LetterInvite entry={entry} onChanged={onChanged} />
              <UnreachableBlock entry={entry} onChanged={onChanged} />
            </>
          )}
        </section>
      </div>
    </div>
  );
}
function InterestRow({ entry, info, onInfo, onChanged }: {
  entry: InterestEntry; info: OwnerLookupInfo; onInfo: (i: OwnerLookupInfo) => void; onChanged: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [locationNow, setLocationNow] = useState<LocationAnswer | null>(null);
  const location = locationNow ?? entry.location;
  const c = entry.customer;
  const sent = entry.invitation && entry.invitation.status !== "FAILED";
  return (
    <li>
      <ExternalRoomCard
        card={entry.room}
        action={
          <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className={CARD_ACTION_CLASS}>
            {open ? "Close request" : "Open request"}
          </button>
        }
        details={
          <>
            <div className="mt-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-700 dark:bg-slate-900" aria-label="Customer">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <span aria-hidden className="flex h-8 w-8 items-center justify-center rounded-full bg-[#0E2F73] text-xs font-bold uppercase text-white">
                    {(c.name || c.email || "?").trim().charAt(0)}
                  </span>
                  <p className="text-xs font-bold text-slate-800 dark:text-slate-100">Customer</p>
                </div>
                <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${STAGE_CLASS[entry.stage]}`}>{STAGE_TEXT[entry.stage]}</span>
              </div>
              <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-3">
                <Field label="Name" value={c.name} />
                <Field label="Email" value={c.email} />
                <Field label="Phone" value={c.phone} />
              </dl>
              {entry.consent.message && <p className="mt-2 text-xs italic text-slate-600 dark:text-slate-300">&ldquo;{entry.consent.message}&rdquo;</p>}
              {entry.consent.fields.length > 0 && (
                <p className="mt-1 text-[11px] text-slate-500">Agreed to share with the provider: {entry.consent.fields.join(", ")}.</p>
              )}
              <p className="mt-1 text-[11px] text-slate-500">{entry.createdAt.slice(0, 16).replace("T", " ")} UTC</p>
            </div>
            {!open && (
            <p className="mt-2">
              <span aria-label="Location verdict" className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${LOCATION_STYLE[location.verdict]}`}>
                {LOCATION_LABEL[location.verdict]}
              </span>
            </p>
            )}
            {entry.outcome && (
              <p role="note" className="mt-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
                Marked as cannot be reached. The customer was told {(entry.outcome.notifiedAt ?? entry.outcome.decidedAt).slice(0, 10)}.
              </p>
            )}
            {sent && (
              <p className="mt-2 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
                {entry.invitation!.status === "LETTER" ? "Owner letter prepared" : entry.invitation!.status === "OPTED_OUT" ? "Owner opted out" : "Invitation emailed"}{" "}
                {entry.invitation!.sentAt.slice(0, 10)}
              </p>
            )}
            {open && <OpenedEntry entry={entry} info={info} onInfo={onInfo} onChanged={onChanged} onLocation={setLocationNow} />}
          </>
        }
      />
    </li>
  );
}

/** Admin: customers who showed interest in an external room. Each entry shows the customer and the room; opening it
 *  looks up the owner (admin only) and offers the invitation to the owner, by email to a contact the source gave or
 *  by a posted letter. */
export function ExternalInterestsManager() {
  const [entries, setEntries] = useState<InterestEntry[] | null>(null);
  const [info, setInfo] = useState<OwnerLookupInfo>(NO_LOOKUP);
  const [sourcing, setSourcing] = useState<SourcingSummary | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const listed = await listInterests();
      setEntries(listed.interests);
      setInfo(listed.ownerLookup);
      setSourcing(listed.sourcing);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section className="space-y-4" aria-label="Interested customers">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-sm text-slate-600 dark:text-slate-300">
            {entries ? `${entries.length} interested customer${entries.length === 1 ? "" : "s"}` : "Loading..."}
          </p>
          <p className="text-[11px] text-slate-500" aria-label="Owner lookup allowance">
            {info.enabled
              ? `Opening a request is free. Looking up an owner uses 1 RentCast request (only needed when nobody can be emailed; emailing the provider uses none). This month: ${info.used} of ${info.cap || "no limit"}.`
              : "Owner lookup is switched off, so opening a request will not look the owner up."}
          </p>
        </div>
        <button
          type="button"
          onClick={load}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-bold text-[#0E2F73] disabled:opacity-50 dark:border-slate-700 dark:text-blue-300"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
        </button>
      </div>
      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
      {sourcing && <SourcingPanel sourcing={sourcing} />}
      {entries && entries.length === 0 && !error && (
        <p className="rounded-2xl border border-dashed border-slate-300 p-6 text-sm text-slate-500 dark:border-slate-700">
          No customer has shown interest in an external room yet. They appear here when a visitor clicks Ask Zoiko Rooms to
          contact the provider on a room from another source.
        </p>
      )}
      <ul className="space-y-4">
        {entries?.map((e) => (
          <InterestRow key={e.key} entry={e} info={info} onInfo={setInfo} onChanged={load} />
        ))}
      </ul>
    </section>
  );
}
