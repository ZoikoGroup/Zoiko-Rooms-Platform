"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { createPortal } from "react-dom";
import { Calendar, Loader2, X } from "lucide-react";
import { ApiError } from "@/lib/api-client";
import { CARD_ACTION_CLASS, ExternalRoomCard, cardTitle } from "@/components/user/ExternalRoomCard";
import { RoundedFilterDropdown } from "@/components/ui/RoundedFilterDropdown";
import { PhoneInputWithCountry } from "@/components/ui/PhoneInputWithCountry";
import { LEAD_SUMMARY_FIELDS, requestProviderContact } from "@/lib/external-search";
import { ExternalRoomFilterBar } from "@/components/user/ExternalRoomFilterBar";
import {
  NO_EXTERNAL_FILTERS,
  externalPropertyTypes,
  externalStates,
  filterExternalCards,
  hasExternalFilters,
  type ExternalFilterInput,
} from "@/lib/external-room-filters";
import { humanizeRoomType, priceStepsFor } from "@/lib/find-a-room-search";
import { formatCurrency, todayIsoDate } from "@/lib/utils";
import { splitPhoneNumber, validatePhoneWithCountry } from "@/lib/phone-validation";
import { findARoomReturn } from "@/lib/safe-next";
import {
  EXTERNAL_MARKETS,
  InterestNotice,
  WebsiteExternalCard,
  WebsiteExternalSearch,
  captureInterest,
  claimExternalCard,
  claimInterests,
  clearStashedSearch,
  getInterestNotice,
  readInterestSecrets,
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

type Phase = "idle" | "claiming" | "capture" | "signup" | "signin" | "consent" | "sending" | "done";

const MIN_CITY_LENGTH = 3;

/** What a renter can ask for under "Objective requirements": the facilities the Find a Room filters know, picked
 *  (several at once) instead of typed. The provider is sent them as one short line, which the server keeps to 120
 *  characters, so the list stops accepting more once that is reached rather than cutting the end off silently. */
const REQUIREMENT_CHOICES = [
  "Furnished", "Part furnished", "Unfurnished", "Wi-Fi", "Workspace", "Laundry", "Kitchen", "Private bathroom",
  "Air conditioning", "Parking", "Balcony", "Step-free entrance", "Lift access", "Pets allowed",
] as const;
const FURNISHING_CHOICES: string[] = ["Furnished", "Part furnished", "Unfurnished"];
const REQUIREMENTS_MAX = 120;

function parseRequirements(text: string | undefined): string[] {
  return (text ?? "").split(",").map((t) => t.trim()).filter(Boolean);
}

/** The popup's title for each step (the same popup style as the Zoiko Rooms apply and room-detail popups). */
const DIALOG_TITLE: Partial<Record<Phase, string>> = {
  capture: "Tell us how to reach you",
  signup: "Saved. Now create your account",
  signin: "Sign in to continue",
  consent: "What may we tell the provider?",
  sending: "What may we tell the provider?",
  done: "Request recorded.",
};

/** A starting country code for the phone box, from the visitor's own market (they can change it). */
const DIAL_CODE: Record<string, string> = { GB: "+44", US: "+1", AU: "+61", IN: "+91", NZ: "+64" };

/** Where sign-in or sign-up brings the visitor back to: their own search, with a marker that picks up the saved
 *  interest as soon as they are signed in. */
function returnPath(): string {
  return findARoomReturn(typeof window === "undefined" ? "" : window.location.search);
}

/** The visitor's own market first (from the browser language), then the rest. A city name can exist in
 *  several countries, so the visitor's region decides which one is tried first. */
function marketOrder(): string[] {
  const all = EXTERNAL_MARKETS.map((m) => m.code as string);
  let region = "";
  try {
    region = (new Intl.Locale(navigator.language).region ?? "").toUpperCase();
  } catch {
    /* no locale: keep the default order */
  }
  return all.includes(region) ? [region, ...all.filter((c) => c !== region)] : all;
}

/**
 * Shown on Find a Room when no Zoiko Rooms listing matches. External sources are searched straight away,
 * market by market, stopping at the first that has rooms. Results are labelled unverified and carry no
 * provider contact, link or exact address. Asking Zoiko Rooms to contact the provider needs a signed-in
 * account and the renter's own consent.
 */
export interface ExternalPin {
  id: string;
  title: string;
  rent: number | null;
  currency: string | null;
  latitude: number;
  longitude: number;
}

export function ExternalRoomSuggestions({
  city,
  displayCurrency,
  rates,
  compact = false,
  onPinsChange,
}: {
  /** Called with the map pins of the external rooms currently shown (approximate positions only). */
  onPinsChange?: (pins: ExternalPin[]) => void;
  /** The phone screen: no card-in-a-card, a heading, and the filters folded behind one button. */
  compact?: boolean;
  city: string;
  /** The currency the visitor browses in: prices and the price filter are shown in it. */
  displayCurrency?: string | null;
  /** Indicative exchange rates (USD per unit). Null = rooms are compared in their own currency only. */
  rates?: Record<string, number> | null;
}) {
  const [searching, setSearching] = useState(false);
  const [result, setResult] = useState<WebsiteExternalSearch | null>(null);
  // The visitor can look past their filters at everything the source returned for the city.
  const [showAll, setShowAll] = useState(false);
  // These filters belong to the external rooms only; the Zoiko Rooms filters above do not touch them.
  const [filterChoice, setFilterChoice] = useState(NO_EXTERNAL_FILTERS);
  const [error, setError] = useState("");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [active, setActive] = useState<WebsiteExternalCard | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [opportunityId, setOpportunityId] = useState<number | null>(null);
  const [message, setMessage] = useState("");
  const [consent, setConsent] = useState<string[]>([]); // nothing is pre-ticked: the renter chooses what to share (ZR-EXT-OC-002 SS9)
  const [details, setDetails] = useState<Record<string, string>>({});
  const [retry, setRetry] = useState(0);
  const [notice, setNotice] = useState<InterestNotice | null>(null);
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState(() => DIAL_CODE[marketOrder()[0]] ?? "+44");
  const [phoneError, setPhoneError] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [mounted, setMounted] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const resumedRef = useRef(false);

  useEffect(() => setMounted(true), []);

  // The steps after "Request verification" open in a popup, not at the foot of the results.
  const dialogOpen = active != null && phase in DIALOG_TITLE;
  // The popup cannot be closed while a request is in flight, so nothing is half-sent.
  const busyNow = saving || phase === "sending" || phase === "claiming";

  function closeDialog() {
    if (busyNow) return;
    setActive(null);
    setPhase("idle");
    setError("");
  }

  useEffect(() => {
    if (!dialogOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeDialog();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dialogOpen, busyNow]);

  // Coming back after signing in or up: if this visitor left their details for a room, link it to their account
  // and carry on at the consent step for that same room. A visitor who is not signed in yet is left alone.
  useEffect(() => {
    if (resumedRef.current) return;
    const marker = new URLSearchParams(window.location.search).get("resume") === "interest";
    if (!marker && readInterestSecrets().length === 0) return;
    resumedRef.current = true;
    (async () => {
      try {
        const { claimed, awaiting } = await claimInterests();
        if (marker) {
          const url = new URL(window.location.href);
          url.searchParams.delete("resume");
          window.history.replaceState(null, "", url.pathname + url.search);
        }
        const first = claimed[0];
        if (first) {
          setActive({
            handle: "", ref: null, title: "", rentIsFrom: false, availabilityText: null, lastSeenAt: null,
            freshness: null, roomDetails: null, ...first.card,
          });
          setOpportunityId(first.opportunityId);
          setDetails({ desired_area: first.card.locationCity ?? "", room_type: humanizeRoomType(first.card.roomType) });
          setPhase("consent");
          if (claimed.length > 1) {
            setNote(`You saved ${claimed.length} rooms. We are continuing with the most recent one; the others are in your room requests.`);
          }
        } else if (awaiting > 0) {
          setNote(
            "We have saved your request. Confirm your email address using the link we sent you, then come back to " +
              "Find a Room and it will carry on from here.",
          );
        }
      } catch {
        /* Not signed in yet (or offline): keep everything saved; it carries on after sign-in. */
      }
    })();
  }, []);

  // Coming back after signing in: restore the results that were on screen. Otherwise search now.
  useEffect(() => {
    const wanted = city.trim();
    // A partial word ("d", "da") is not a place; searching it would spend a source request for nothing.
    if (wanted.length < MIN_CITY_LENGTH) {
      setResult(null);
      return;
    }
    const stashed = readStashedSearch();
    if (stashed && stashed.city.toLowerCase() === wanted.toLowerCase()) {
      setResult(stashed.result);
      return;
    }
    const controller = new AbortController();
    abortRef.current?.abort();
    abortRef.current = controller;
    setSearching(true);
    setError("");
    setActive(null);
    setPhase("idle");
    setResult(null);
    setShowAll(false);
    (async () => {
      let last: WebsiteExternalSearch | null = null;
      try {
        for (const code of marketOrder()) {
          const found = await searchExternalRooms(wanted, code, controller.signal);
          last = found;
          // Stop at the first market with rooms, or when a check could not complete (never guess).
          if (found.cards.length > 0 || found.messageCode === "ZR-SRCH-001") {
            stashSearch(wanted, code, found);
            break;
          }
        }
        if (!controller.signal.aborted) setResult(last);
      } catch (err) {
        // A search the visitor replaced by typing more is cancelled on purpose; it is not an error.
        if (!controller.signal.aborted && (err as Error).name !== "AbortError") setError((err as Error).message);
      } finally {
        if (!controller.signal.aborted) setSearching(false);
      }
    })();
    return () => controller.abort();
  }, [city, retry]);

  async function startContact(card: WebsiteExternalCard) {
    setActive(card);
    setError("");
    setPhase("claiming");
    try {
      const claimed = await claimExternalCard(card.handle);
      setOpportunityId(claimed.opportunityId);
      setDetails({ desired_area: card.locationCity ?? city, room_type: humanizeRoomType(card.roomType) });
      setPhase("consent");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        // Not signed in. Ask for an email and phone first (with the notice) so the request is not lost while they
        // create an account; if saving interest is switched off, fall back to plain sign-in.
        const saved = await getInterestNotice();
        setNotice(saved);
        setPhase(saved.enabled ? "capture" : "signin");
      } else if (err instanceof ApiError && err.status === 410) {
        // The result expired: drop it and search again for fresh ones.
        setPhase("idle");
        setActive(null);
        setResult(null);
        clearStashedSearch();
        setRetry((n) => n + 1);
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

  async function submitInterest() {
    if (!active) return;
    setError("");
    const { countryCode, digits } = splitPhoneNumber(phone);
    const phoneMsg = validatePhoneWithCountry(countryCode, digits);
    if (phoneMsg) {
      setPhoneError(phoneMsg);
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError("Please enter a valid email address.");
      return;
    }
    setSaving(true);
    try {
      await captureInterest(active.handle, email, phone);
      setPhase("signup");
    } catch (err) {
      if (err instanceof ApiError && err.status === 410) {
        setPhase("idle");
        setActive(null);
        setResult(null);
        clearStashedSearch();
        setRetry((n) => n + 1);
        return;
      }
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  // The choices for the dropdowns in the consent step: the same room types as the page's Room Type filter, and the same
  // price steps (in the same currency) as its Price filter, so the two never look or read differently.
  const roomTypeChoices = useMemo(() => {
    const seen = new Set<string>();
    const add = (v: string | null | undefined) => {
      const t = humanizeRoomType(v);
      if (t) seen.add(t);
    };
    result?.cards.forEach((card) => add(card.roomType));
    add(details.room_type);
    ["Private room", "Entire place", "Shared room", "Studio"].forEach(add);
    return [...seen].sort((a, b) => a.localeCompare(b)).map((t) => ({ value: t, label: t }));
  }, [result, details.room_type]);

  const budgetChoices = useMemo(() => {
    const currency = displayCurrency || active?.currency || "USD";
    const steps = priceStepsFor(currency, rates);
    const top = Math.max(...steps);
    const fmt = (n: number) => formatCurrency(n, currency);
    return [
      ...steps.map((v) => ({ value: `Up to ${fmt(v)} / month`, label: `Up to ${fmt(v)}` })),
      { value: `Above ${fmt(top)} / month`, label: `Above ${fmt(top)}` },
    ];
  }, [displayCurrency, rates, active]);

  function toggleConsent(key: string) {
    setConsent((cur) => (cur.includes(key) ? cur.filter((k) => k !== key) : [...cur, key]));
  }

  // The external filters, applied here to the rooms already returned. Changing one never triggers a new
  // search, so it never costs a request to a source.
  const filters: ExternalFilterInput = useMemo(
    () => ({ ...filterChoice, priceCurrency: displayCurrency || "USD", rates: rates ?? null }),
    [filterChoice, displayCurrency, rates],
  );
  const filtered = useMemo(() => (result ? filterExternalCards(result.cards, filters) : null), [result, filters]);
  const propertyTypes = useMemo(() => externalPropertyTypes(result?.cards ?? []), [result]);
  const states = useMemo(() => externalStates(result?.cards ?? []), [result]);
  const filtersActive = hasExternalFilters(filters);
  const visibleCards = result ? (filtered && !showAll ? filtered.cards : result.cards) : [];
  const pinsKey = visibleCards
    .map((c) => `${c.handle}|${c.roomDetails?.approxLatitude ?? ""}|${c.roomDetails?.approxLongitude ?? ""}`)
    .join(";");
  useEffect(() => {
    if (!onPinsChange) return;
    onPinsChange(
      visibleCards.flatMap((c) =>
        typeof c.roomDetails?.approxLatitude === "number" && typeof c.roomDetails?.approxLongitude === "number"
          ? [{
              id: c.handle,
              title: c.title,
              rent: c.rentMonthly,
              currency: c.currency,
              latitude: c.roomDetails.approxLatitude,
              longitude: c.roomDetails.approxLongitude,
            }]
          : [],
      ),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pinsKey, onPinsChange]);

  if (!searching && !result && !error && !active && !note) return null;
  return (
    <section
      aria-label="External room search"
      className={
        compact
          ? "mt-2 text-left"
          : "mt-6 rounded-3xl border border-slate-200 bg-white p-4 text-left sm:p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900"
      }
    >
      {compact && (searching || result || error) && (
        <h2 className="mb-2 text-[15px] font-bold text-primary-700 dark:text-white">Rooms from other sources</h2>
      )}
      {searching && (
        <p role="status" className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
          <Loader2 className="h-4 w-4 animate-spin" /> Checking approved external sources for rooms...
        </p>
      )}

      {error && !dialogOpen && (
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
          <p className={compact ? "text-xs text-slate-600 dark:text-slate-400" : "text-sm text-slate-600 dark:text-slate-400"}>
            {COPY["ZR-EXT-003"]}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400" aria-label="How external rooms are chosen">
            Newest listings first. Rooms advertised for a long time are left out, because they may already be taken.
          </p>

          {compact && (
            <button
              type="button"
              aria-expanded={filtersOpen}
              onClick={() => setFiltersOpen((o) => !o)}
              className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 dark:border-white/15 dark:text-slate-200"
            >
              {filtersOpen ? "Hide filters" : "Filters"}
              {filtersActive && !filtersOpen ? " (on)" : ""}
            </button>
          )}
          {(!compact || filtersOpen) && (
          <ExternalRoomFilterBar
            value={filters}
            onChange={(next) => {
              const { priceCurrency: _c, rates: _r, ...choice } = next;
              void _c; void _r;
              setFilterChoice(choice);
            }}
            propertyTypes={propertyTypes}
            states={states}
            city={city}
          />
          )}

          {filtered && filtersActive && (
            <div className="mt-3 space-y-1 text-xs text-slate-600 dark:text-slate-400" aria-label="External room filters">
              {showAll ? (
                <p>
                  Showing all {filtered.total} external rooms. Your filters are not applied.{" "}
                  <button type="button" onClick={() => setShowAll(false)} className="font-bold text-[#0E2F73] underline dark:text-blue-300">
                    Apply my filters
                  </button>
                </p>
              ) : (
                <>
                  {filtered.applied.length > 0 && (
                    <p>
                      Showing {filtered.cards.length} of {filtered.total} external rooms: {filtered.applied.join(" · ")}.
                      A room that does not state a value is left out when you filter on it.
                    </p>
                  )}
                  {filtered.hiddenByCurrency > 0 && (
                    <p>
                      {filtered.hiddenByCurrency} room{filtered.hiddenByCurrency === 1 ? "" : "s"} left out of the price
                      limit because we cannot compare {filtered.hiddenByCurrency === 1 ? "its" : "their"} currency.
                    </p>
                  )}
                </>
              )}
            </div>
          )}

          {filtered && !showAll && filtered.cards.length === 0 && (
            <div role="status" className="mt-4 rounded-2xl bg-slate-50 p-4 text-sm text-slate-700 dark:bg-slate-800 dark:text-slate-300">
              <p>
                No external rooms match your filters. {filtered.total} external room{filtered.total === 1 ? " is" : "s are"}{" "}
                available in {city.trim() || "this area"}.
              </p>
              <button
                type="button"
                onClick={() => setShowAll(true)}
                className="mt-2 rounded-xl border border-slate-200 px-4 py-2 text-xs font-bold text-[#0E2F73] dark:border-slate-700 dark:text-blue-300"
              >
                Show all {filtered.total} external rooms
              </button>
            </div>
          )}

          {/* The same two-column grid the Zoiko Rooms listing cards use, so each card is the same size. */}
          <ul className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
            {visibleCards.map((card) => (
              <li key={card.handle}>
                <ExternalRoomCard
                  card={card}
                  displayCurrency={displayCurrency || null}
                  rates={rates ?? null}
                  action={
                    <button
                      type="button"
                      onClick={() => startContact(card)}
                      disabled={phase === "claiming" || phase === "sending"}
                      className={CARD_ACTION_CLASS}
                    >
                      Request verification
                    </button>
                  }
                />
              </li>
            ))}
          </ul>
        </>
      )}

      {note && (
        <p role="status" className="mt-5 rounded-2xl bg-amber-50 p-4 text-sm text-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
          {note}
        </p>
      )}


      {dialogOpen && active && mounted &&
        createPortal(
          <div className="fixed inset-0 z-[70] flex items-center justify-center p-4">
            <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs" onClick={closeDialog} />
            <div
              role="dialog"
              aria-modal="true"
              aria-label={DIALOG_TITLE[phase] ?? "Contact the provider"}
              className="relative z-10 max-h-[88dvh] w-full max-w-lg overflow-y-auto rounded-3xl bg-white p-5 text-left shadow-2xl sm:max-h-[90vh] sm:p-6 animate-in fade-in zoom-in-95 duration-150 dark:bg-slate-900"
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <span className="text-[11px] font-bold uppercase tracking-wider text-[#D80B0B]">External room</span>
                  <h3 className="mt-0.5 font-heading text-lg font-extrabold leading-snug sm:text-xl text-[#0E2F73] dark:text-white">
                    {DIALOG_TITLE[phase]}
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400">Your request: {cardTitle(active)}</p>
                </div>
                <button
                  type="button"
                  onClick={closeDialog}
                  aria-label="Close"
                  className="-m-1 rounded-full p-2.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              {/* Step 1 for a visitor who is not signed in: leave an email and phone so the request is not lost. */}
              {phase === "capture" && notice && (
                <form
                  aria-label="Your contact details"
                  className="mt-4 space-y-3 text-sm"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void submitInterest();
                  }}
                >
                  <p className="text-xs text-slate-600 dark:text-slate-400">
                    Leave your email and phone, then create your account to continue.
                  </p>
                  <label className="block text-xs font-semibold text-slate-800 dark:text-slate-200">
                    Email address
                    <input
                      type="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      autoComplete="email"
                      maxLength={254}
                      required
                      autoFocus
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-3 text-base font-normal sm:py-2.5 sm:text-sm dark:border-slate-700 dark:bg-slate-800"
                    />
                  </label>
                  <PhoneInputWithCountry
                    value={phone}
                    onChange={(full) => {
                      setPhone(full);
                      if (phoneError) setPhoneError("");
                    }}
                    error={phoneError}
                    onErrorChange={setPhoneError}
                  />
                  <label className="flex items-start gap-2 text-xs text-slate-700 dark:text-slate-300">
                    <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} className="mt-0.5" />
                    <span>{notice.text}</span>
                  </label>
                  {error && (
                    <p role="alert" className="text-xs text-red-600">
                      {error}
                    </p>
                  )}
                  <button
                    type="submit"
                    disabled={saving || !accepted || !email.trim()}
                    className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#0E2F73] px-5 py-3 text-sm font-bold text-white hover:bg-[#0B2560] disabled:opacity-50 sm:w-auto sm:py-2.5 sm:text-xs"
                  >
                    {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    Save and continue
                  </button>
                </form>
              )}

              {/* Step 2: details saved; create the account (or sign in) and come straight back to this room. */}
              {phase === "signup" && (
                <div role="status" className="mt-4 space-y-3 text-sm">
                  <p className="text-slate-600 dark:text-slate-400">
                    We have kept your interest. Once you have an account you will pick up right here and choose what to
                    share. Nothing has been sent to the provider.
                  </p>
                  <div className="flex flex-col gap-2.5 sm:flex-row sm:flex-wrap sm:gap-3">
                    <Link
                      href={`/account/register?next=${returnPath()}&email=${encodeURIComponent(email.trim())}&phone=${encodeURIComponent(phone)}`}
                      className="rounded-xl bg-[#0E2F73] px-4 py-3 text-center text-sm font-bold text-white hover:bg-[#0B2560] sm:py-2 sm:text-xs"
                    >
                      Sign up to create your account
                    </Link>
                    <Link
                      href={`/account/login?next=${returnPath()}`}
                      className="rounded-xl border border-slate-200 px-4 py-3 text-center text-sm font-bold text-[#0E2F73] sm:py-2 sm:text-xs dark:border-slate-700 dark:text-blue-300"
                    >
                      I already have an account
                    </Link>
                  </div>
                </div>
              )}

              {/* Fallback when saving interest is switched off: plain sign-in, still returning to this search. */}
              {phase === "signin" && (
                <div role="status" className="mt-4 space-y-3 text-sm">
                  <p className="text-slate-600 dark:text-slate-400">
                    Your permission is required before we introduce you to this provider, and that needs a Zoiko Rooms
                    account. Nothing has been shared.
                  </p>
                  <div className="flex flex-col gap-2.5 sm:flex-row sm:gap-3">
                    <Link
                      href={`/account/login?next=${returnPath()}`}
                      className="rounded-xl bg-[#0E2F73] px-4 py-3 text-center text-sm font-bold text-white hover:bg-[#0B2560] sm:py-2 sm:text-xs"
                    >
                      Sign in
                    </Link>
                    <Link
                      href={`/account/register?next=${returnPath()}`}
                      className="rounded-xl border border-slate-200 px-4 py-3 text-center text-sm font-bold text-[#0E2F73] sm:py-2 sm:text-xs dark:border-slate-700 dark:text-blue-300"
                    >
                      Create an account
                    </Link>
                  </div>
                </div>
              )}

              {(phase === "consent" || phase === "sending") && (
                <div className="mt-4">
                  <p className="rounded-xl bg-slate-50 px-3.5 py-3 text-xs leading-relaxed text-slate-600 dark:bg-slate-800/60 dark:text-slate-400">
                    The provider is not told your name or contact details at this stage, only what you tick below. They
                    will be asked to verify and agree to our terms first, and you choose later whether to share more.
                  </p>
                  <p className="mt-4 text-[11px] font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                    Choose what to share
                  </p>
                  <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {LEAD_SUMMARY_FIELDS.map((f) => {
                      const on = consent.includes(f.key);
                      return (
                        <div
                          key={f.key}
                          className={`rounded-xl border p-3 text-xs transition-colors ${on && f.key === "requirements" ? "sm:col-span-2" : ""} ${
                            on
                              ? "border-[#0E2F73] bg-blue-50/60 dark:border-blue-400 dark:bg-blue-950/30"
                              : "border-slate-200 hover:border-slate-300 dark:border-slate-700 dark:hover:border-slate-600"
                          }`}
                        >
                          <label className="flex cursor-pointer items-start gap-2.5 font-semibold text-slate-800 dark:text-slate-200">
                            <input
                              type="checkbox"
                              checked={on}
                              onChange={() => toggleConsent(f.key)}
                              className="mt-0.5 h-4 w-4 shrink-0 accent-[#0E2F73]"
                            />
                            <span className="leading-snug">{f.label}</span>
                          </label>
                          {on && f.key === "move_in_window" && (
                            <div className="mt-2.5 flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3.5 focus-within:border-[#0C2B4E] focus-within:ring-2 focus-within:ring-primary-500/20 dark:border-slate-700 dark:bg-slate-800">
                              <Calendar className="size-3.5 shrink-0 text-[#0E2F73] dark:text-blue-400" />
                              <input
                                type="date"
                                min={todayIsoDate()}
                                value={details[f.key] ?? ""}
                                onChange={(e) => setDetails((d) => ({ ...d, [f.key]: e.target.value }))}
                                className="h-10 w-full bg-transparent text-xs font-medium text-[#0C2B4E] outline-none dark:text-slate-200"
                                aria-label={f.label}
                              />
                            </div>
                          )}
                          {on && (f.key === "budget_band" || f.key === "room_type") && (
                            <div className="mt-2.5">
                              <RoundedFilterDropdown
                                value={details[f.key] ?? ""}
                                onChange={(v) => setDetails((d) => ({ ...d, [f.key]: v }))}
                                options={f.key === "room_type" ? roomTypeChoices : budgetChoices}
                                placeholder={f.key === "room_type" ? "Select a room type" : "Select a budget"}
                                size="sm"
                              />
                            </div>
                          )}
                          {on && f.key === "requirements" && (() => {
                            const picked = parseRequirements(details.requirements);
                            const toggle = (item: string) => {
                              let next = picked.includes(item) ? picked.filter((x) => x !== item) : [...picked, item];
                              // furnishing is one answer, not several
                              if (!picked.includes(item) && FURNISHING_CHOICES.includes(item)) {
                                next = next.filter((x) => x === item || !FURNISHING_CHOICES.includes(x));
                              }
                              if (next.join(", ").length > REQUIREMENTS_MAX) return;
                              setDetails((d) => ({ ...d, requirements: next.join(", ") }));
                            };
                            const full = picked.join(", ").length >= REQUIREMENTS_MAX - 12;
                            return (
                              <div className="mt-2.5">
                                <div role="group" aria-label="Facilities you need" className="flex flex-wrap gap-1.5">
                                  {REQUIREMENT_CHOICES.map((item) => {
                                    const isOn = picked.includes(item);
                                    return (
                                      <button
                                        key={item}
                                        type="button"
                                        aria-pressed={isOn}
                                        onClick={() => toggle(item)}
                                        className={`rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                                          isOn
                                            ? "border-[#0E2F73] bg-[#0E2F73] text-white"
                                            : "border-slate-200 bg-white text-slate-700 hover:border-slate-300 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                                        }`}
                                      >
                                        {item}
                                      </button>
                                    );
                                  })}
                                </div>
                                <p className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                                  {picked.length === 0
                                    ? "Pick as many as you need."
                                    : full
                                      ? "That is the most that can be sent. Remove one to add another."
                                      : `${picked.length} selected`}
                                </p>
                              </div>
                            );
                          })()}
                          {on && f.key !== "move_in_window" && f.key !== "budget_band" && f.key !== "room_type" && f.key !== "requirements" && (
                            <input
                              type="text"
                              value={details[f.key] ?? ""}
                              onChange={(e) => setDetails((d) => ({ ...d, [f.key]: e.target.value }))}
                              className="mt-2.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-base font-normal sm:text-sm text-slate-900 outline-none focus:border-[#0E2F73] focus:ring-2 focus:ring-blue-200 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                              aria-label={f.label}
                            />
                          )}
                        </div>
                      );
                    })}
                  </div>

                  <label className="mt-4 block text-[11px] font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                    Note for the provider <span className="font-medium normal-case tracking-normal">(optional)</span>
                    <textarea
                      value={message}
                      onChange={(e) => setMessage(e.target.value)}
                      maxLength={500}
                      placeholder="Do not include phone numbers or email addresses"
                      className="mt-1.5 w-full resize-none rounded-xl border border-slate-200 bg-white p-3 text-base font-normal sm:text-sm normal-case tracking-normal text-slate-900 outline-none focus:border-[#0E2F73] focus:ring-2 focus:ring-blue-200 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                      rows={3}
                    />
                    <span className="mt-1 block text-right text-[11px] font-normal normal-case tracking-normal text-slate-400">
                      {message.length}/500
                    </span>
                  </label>
                  {error && (
                    <p role="alert" className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                      {error}
                    </p>
                  )}
                  <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-slate-100 pt-4 dark:border-slate-800">
                    <button
                      type="button"
                      onClick={sendRequest}
                      disabled={phase === "sending" || consent.length === 0}
                      className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#0E2F73] px-6 py-3 text-sm font-bold text-white hover:bg-[#0B2560] disabled:opacity-50 sm:w-auto sm:py-2.5"
                    >
                      {phase === "sending" && <Loader2 className="h-4 w-4 animate-spin" />}
                      Send request
                    </button>
                    {consent.length === 0 && (
                      <span className="text-xs text-slate-500 dark:text-slate-400">Tick at least one item to share.</span>
                    )}
                  </div>
                </div>
              )}

              {phase === "done" && (
                <div role="status" className="mt-4 rounded-2xl bg-emerald-50 p-4 text-sm text-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
                  <p>
                    We will invite the provider to verify this opportunity. No details have been shared with them. Track the
                    request, and decide what to share later, in{" "}
                    <Link href="/account/room-requests" className="font-semibold underline">
                      your room requests
                    </Link>
                    .
                  </p>
                </div>
              )}
            </div>
          </div>,
          document.body,
        )}
    </section>
  );
}
