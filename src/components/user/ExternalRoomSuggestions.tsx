"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Clock, Loader2, MapPin, ShieldAlert } from "lucide-react";
import { ApiError } from "@/lib/api-client";
import { DEFAULT_LEAD_SUMMARY, LEAD_SUMMARY_FIELDS, requestProviderContact } from "@/lib/external-search";
import {
  EXTERNAL_MARKETS,
  WebsiteExternalCard,
  WebsiteExternalSearch,
  claimExternalCard,
  clearStashedSearch,
  readStashedSearch,
  searchExternalRooms,
  stashSearch,
} from "@/lib/website-external-search";

/** ZR-SEARCH-003 Appendix D customer copy, so wording matches the specification. */
const COPY = {
  "ZR-SRCH-001": "We couldn't complete your search right now. Please try again. We have not checked external sources.",
  "ZR-SRCH-002": "No verified Zoiko Rooms listings match your filters. You can change your search or request an external search.",
  "ZR-EXT-003": "This opportunity comes from an external source. Availability and authority to list have not yet been verified.",
} as const;

function price(card: WebsiteExternalCard): string | null {
  if (card.rentMonthly == null) return null;
  try {
    const amount = new Intl.NumberFormat("en-GB", {
      style: "currency",
      currency: card.currency ?? "GBP",
      maximumFractionDigits: 0,
    }).format(card.rentMonthly);
    return `${card.rentIsFrom ? "From " : ""}${amount} / month`;
  } catch {
    return `${card.rentMonthly} / month`;
  }
}

type Phase = "idle" | "claiming" | "signin" | "consent" | "sending" | "done";

/**
 * Shown on Find a Room when no Zoiko Rooms listing matches. The visitor opts in
 * to searching approved external sources; results are labelled unverified and
 * carry no provider contact, link or exact address. Asking Zoiko Rooms to
 * contact the provider needs a signed-in account and the renter's own consent.
 */
export function ExternalRoomSuggestions({ city }: { city: string }) {
  const [country, setCountry] = useState("");
  const [searching, setSearching] = useState(false);
  const [result, setResult] = useState<WebsiteExternalSearch | null>(null);
  const [error, setError] = useState("");
  const [active, setActive] = useState<WebsiteExternalCard | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [opportunityId, setOpportunityId] = useState<number | null>(null);
  const [message, setMessage] = useState("");
  const [consent, setConsent] = useState<string[]>(DEFAULT_LEAD_SUMMARY);
  const [details, setDetails] = useState<Record<string, string>>({});
  const abortRef = useRef<AbortController | null>(null);

  // Coming back after signing in to continue: restore the results that were on screen.
  useEffect(() => {
    const stashed = readStashedSearch();
    if (stashed && stashed.city.toLowerCase() === city.trim().toLowerCase()) {
      setCountry(stashed.country);
      setResult(stashed.result);
    }
    return () => abortRef.current?.abort();
  }, [city]);

  async function runSearch() {
    if (!country || !city.trim()) return;
    abortRef.current?.abort();
    abortRef.current = new AbortController();
    setSearching(true);
    setError("");
    setActive(null);
    setPhase("idle");
    try {
      const found = await searchExternalRooms(city, country, abortRef.current.signal);
      setResult(found);
      stashSearch(city, country, found);
    } catch (err) {
      if ((err as Error).name !== "AbortError") setError((err as Error).message);
    } finally {
      setSearching(false);
    }
  }

  async function startContact(card: WebsiteExternalCard) {
    setActive(card);
    setError("");
    setPhase("claiming");
    try {
      const claimed = await claimExternalCard(card.handle);
      setOpportunityId(claimed.opportunityId);
      setDetails({ desired_area: card.locationCity ?? city, room_type: card.roomType ?? "" });
      setPhase("consent");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setPhase("signin");
      } else if (err instanceof ApiError && err.status === 410) {
        setError(err.message);
        setPhase("idle");
        setActive(null);
        setResult(null);
        clearStashedSearch();
      } else {
        setError((err as Error).message);
        setPhase("idle");
      }
    }
  }

  async function sendRequest() {
    if (opportunityId == null) return;
    setPhase("sending");
    setError("");
    try {
      await requestProviderContact(opportunityId, {
        message: message.trim() || "Please connect me with the provider.",
        consentFields: consent,
        leadDetails: Object.fromEntries(
          Object.entries(details).filter(([k, v]) => consent.includes(k) && v.trim()),
        ),
      });
      clearStashedSearch();
      setPhase("done");
    } catch (err) {
      setError((err as Error).message);
      setPhase("consent");
    }
  }

  function toggleConsent(key: string) {
    setConsent((cur) => (cur.includes(key) ? cur.filter((k) => k !== key) : [...cur, key]));
  }

  const offer = !result;
  return (
    <section
      aria-label="External room search"
      className="mt-6 rounded-3xl border border-slate-200 bg-white p-6 text-left shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      {offer && (
        <>
          <h3 className="font-heading text-lg font-extrabold text-[#0E2F73] dark:text-white">
            Search approved external sources?
          </h3>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            {COPY["ZR-SRCH-002"]} External results are not Zoiko Rooms listings and have not been verified.
          </p>
          <div className="mt-4 flex flex-wrap items-end gap-3">
            <label className="text-xs font-semibold text-slate-700 dark:text-slate-300">
              Country
              <select
                value={country}
                onChange={(e) => setCountry(e.target.value)}
                className="mt-1 block rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              >
                <option value="">Choose a country</option>
                {EXTERNAL_MARKETS.map((m) => (
                  <option key={m.code} value={m.code}>
                    {m.label}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              onClick={runSearch}
              disabled={!country || !city.trim() || searching}
              className="flex items-center gap-2 rounded-xl bg-[#0E2F73] px-5 py-2.5 text-xs font-bold text-white hover:bg-[#0B2560] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {searching && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Search external sources
            </button>
          </div>
          {!city.trim() && (
            <p className="mt-2 text-xs text-slate-500">Enter a city above to search external sources.</p>
          )}
        </>
      )}

      {error && (
        <p role="alert" className="mt-3 text-sm text-red-600">
          {error}
        </p>
      )}

      {result && result.messageCode === "ZR-SRCH-001" && (
        <p role="alert" className="mt-3 text-sm text-slate-700 dark:text-slate-300">
          {COPY["ZR-SRCH-001"]}
        </p>
      )}

      {result && result.cards.length === 0 && result.messageCode !== "ZR-SRCH-001" && (
        <p className="mt-3 text-sm text-slate-700 dark:text-slate-300">
          {result.disclosureText || COPY["ZR-SRCH-002"]} Try another area, or save this search for alerts.
        </p>
      )}

      {result && result.cards.length > 0 && (
        <>
          <p className="text-sm text-slate-600 dark:text-slate-400">{COPY["ZR-EXT-003"]}</p>
          <ul className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
            {result.cards.map((card) => (
              <li
                key={card.handle}
                aria-label="External room listing, not verified by Zoiko Rooms. Availability not confirmed."
                className="rounded-2xl border border-slate-200 p-4 dark:border-slate-700"
              >
                <div className="flex items-start justify-between gap-2">
                  <p className="font-semibold text-slate-900 dark:text-white">{card.title}</p>
                  <span className="flex shrink-0 items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-800 ring-1 ring-amber-200">
                    <ShieldAlert className="h-3 w-3" /> Not verified by Zoiko Rooms
                  </span>
                </div>
                <p className="mt-1 flex items-center gap-1 text-xs text-slate-600 dark:text-slate-400">
                  <MapPin className="h-3 w-3" />
                  {[card.locationCity, card.locationRegion, card.locationCountry].filter(Boolean).join(", ")}
                </p>
                {price(card) && <p className="mt-1 text-sm font-bold text-[#0E2F73] dark:text-blue-300">{price(card)}</p>}
                <p className="mt-1 flex items-center gap-1 text-[11px] text-slate-500">
                  <Clock className="h-3 w-3" />
                  {card.availabilityText ?? "Appears listed; availability not confirmed"}
                </p>
                <button
                  type="button"
                  onClick={() => startContact(card)}
                  disabled={phase === "claiming" || phase === "sending"}
                  className="mt-3 rounded-xl bg-[#0E2F73] px-4 py-2 text-xs font-bold text-white hover:bg-[#0B2560] disabled:opacity-50"
                >
                  Ask Zoiko Rooms to contact the provider
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      {active && phase === "signin" && (
        <div role="status" className="mt-5 rounded-2xl bg-slate-50 p-4 text-sm dark:bg-slate-800">
          <p className="font-semibold text-slate-900 dark:text-white">Sign in to continue</p>
          <p className="mt-1 text-slate-600 dark:text-slate-400">
            Your permission is required before we introduce you to this provider, and that needs a Zoiko Rooms account.
            Nothing has been shared.
          </p>
          <div className="mt-3 flex gap-3">
            <Link
              href="/account/login?next=/find-a-room"
              className="rounded-xl bg-[#0E2F73] px-4 py-2 text-xs font-bold text-white hover:bg-[#0B2560]"
            >
              Sign in
            </Link>
            <Link
              href="/account/register"
              className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-bold text-[#0E2F73] dark:border-slate-700 dark:text-blue-300"
            >
              Create an account
            </Link>
          </div>
        </div>
      )}

      {active && (phase === "consent" || phase === "sending") && (
        <div className="mt-5 rounded-2xl bg-slate-50 p-4 dark:bg-slate-800">
          <p className="font-semibold text-slate-900 dark:text-white">What may we tell the provider?</p>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
            The provider is not told your name or contact details at this stage, only what you tick below. They will be
            asked to verify and agree to our terms first, and you choose later whether to share more.
          </p>
          <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
            {LEAD_SUMMARY_FIELDS.map((f) => (
              <div key={f.key} className="text-xs">
                <label className="flex items-center gap-2 font-medium text-slate-800 dark:text-slate-200">
                  <input type="checkbox" checked={consent.includes(f.key)} onChange={() => toggleConsent(f.key)} />
                  {f.label}
                </label>
                {consent.includes(f.key) && (
                  <input
                    type="text"
                    value={details[f.key] ?? ""}
                    onChange={(e) => setDetails((d) => ({ ...d, [f.key]: e.target.value }))}
                    className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1 dark:border-slate-700 dark:bg-slate-900"
                    aria-label={f.label}
                  />
                )}
              </div>
            ))}
          </div>
          <textarea
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            maxLength={500}
            placeholder="Optional note (do not include phone numbers or email addresses)"
            className="mt-3 w-full rounded-xl border border-slate-200 p-2 text-sm dark:border-slate-700 dark:bg-slate-900"
            rows={2}
          />
          <button
            type="button"
            onClick={sendRequest}
            disabled={phase === "sending" || consent.length === 0}
            className="mt-3 flex items-center gap-2 rounded-xl bg-[#0E2F73] px-5 py-2.5 text-xs font-bold text-white hover:bg-[#0B2560] disabled:opacity-50"
          >
            {phase === "sending" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Send request
          </button>
        </div>
      )}

      {phase === "done" && (
        <div role="status" className="mt-5 rounded-2xl bg-emerald-50 p-4 text-sm text-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
          <p className="font-semibold">Request recorded.</p>
          <p className="mt-1">
            We will invite the provider to verify this opportunity. No details have been shared with them. Track the
            request, and decide what to share later, in{" "}
            <Link href="/account/room-requests" className="font-semibold underline">
              your room requests
            </Link>
            .
          </p>
        </div>
      )}
    </section>
  );
}
