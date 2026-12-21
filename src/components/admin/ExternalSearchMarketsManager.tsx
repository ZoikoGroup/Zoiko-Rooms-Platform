"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { ApiError, apiClientFetch } from "@/lib/api-client";

type Pack = {
  market_code: string;
  version: number;
  status: "DRAFT" | "ACTIVE" | "SUSPENDED";
  legal_approved: boolean;
  privacy_approved: boolean;
  commercial_approved: boolean;
  approved_by: string | null;
  external_search_enabled: boolean;
  public_visitor_search_enabled: boolean;
  public_fetch_enabled: boolean;
  provider_outreach_enabled: boolean;
  permitted_outreach_channels: string[];
  direct_contact_release_enabled: boolean;
  lawful_basis_note: string;
  privacy_notice_url: string | null;
  sender_legal_entity: string;
  lead_protection_days: number | null;
  terms_version: string;
  prohibited_search_terms: string[];
};
type Flag = { name: string; value: boolean; description: string };

const PACKS = "/api/admin/external-search/market-packs";
const FLAGS = "/api/admin/feature-flags";
/** The two switches search needs. Contacting owners is never switched on or off from this page. */
const SEARCH_FLAGS = ["external.search_fallback", "external.public_search_fallback"] as const;
/** Regions offered in the list; any region that already has a pack is added too. */
const REGIONS: Record<string, string> = { US: "United States", GB: "United Kingdom" };

const CARD = "rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900";
const INPUT =
  "rounded-xl bg-slate-50 px-3 py-2 text-sm outline-none ring-1 ring-slate-200 focus:ring-2 focus:ring-primary-400 dark:bg-slate-800 dark:text-slate-100 dark:ring-slate-700";

/**
 * Super admin: pick a region and turn other-source (RentCast) room search on or off for it. Turning it on publishes an
 * ACTIVE pack (a new version; history is kept) with search, visitor search and fetch on. Whatever the region already
 * says about contacting owners is carried over unchanged, and a new region starts with owner contact off.
 */
export function ExternalSearchMarketsManager() {
  const [packs, setPacks] = useState<Pack[]>([]);
  const [flags, setFlags] = useState<Flag[]>([]);
  const [region, setRegion] = useState("US");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const [p, f] = await Promise.all([apiClientFetch<Pack[]>(PACKS), apiClientFetch<{ flags: Flag[] }>(FLAGS)]);
      setPacks(p);
      setFlags(f.flags.filter((flag) => (SEARCH_FLAGS as readonly string[]).includes(flag.name)));
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof ApiError ? err.message : "Failed to load external search settings" });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const latest = useMemo(() => {
    const byMarket = new Map<string, Pack>();
    for (const pack of packs) {
      const seen = byMarket.get(pack.market_code);
      if (!seen || pack.version > seen.version) byMarket.set(pack.market_code, pack);
    }
    return byMarket;
  }, [packs]);

  const regions = useMemo(() => {
    const codes = new Set([...Object.keys(REGIONS), ...latest.keys()]);
    return [...codes].sort();
  }, [latest]);

  const flagOn = (name: string) => flags.find((f) => f.name === name)?.value === true;
  const current = latest.get(region);
  const searchOn =
    !!current && current.status === "ACTIVE" && current.legal_approved && current.privacy_approved && current.commercial_approved
    && current.external_search_enabled && current.public_visitor_search_enabled;
  const switchesOn = SEARCH_FLAGS.every(flagOn);

  async function toggleFlag(name: string, value: boolean) {
    setBusy(true);
    setMessage(null);
    try {
      await apiClientFetch(`${FLAGS}/${encodeURIComponent(name)}`, {
        method: "PUT",
        body: JSON.stringify({ value, note: "Set from the admin External search page" }),
      });
      setMessage({ tone: "ok", text: `Turned ${value ? "on" : "off"}: ${name}` });
      await load();
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof ApiError ? err.message : "Could not change the switch" });
    } finally {
      setBusy(false);
    }
  }

  async function setRegionSearch(on: boolean) {
    const label = REGIONS[region] ? `${region} (${REGIONS[region]})` : region;
    const sure = window.confirm(
      on
        ? `Turn on search of other sources for ${label}?\n\nThis records, under your name, that Legal, Privacy and Commercial have approved it for this region.`
        : `Turn off search of other sources for ${label}?`,
    );
    if (!sure) return;
    setBusy(true);
    setMessage(null);
    try {
      await apiClientFetch(`${PACKS}/${region}`, {
        method: "PUT",
        body: JSON.stringify({
          status: on ? "ACTIVE" : "SUSPENDED",
          legal_approved: on ? true : current?.legal_approved ?? false,
          privacy_approved: on ? true : current?.privacy_approved ?? false,
          commercial_approved: on ? true : current?.commercial_approved ?? false,
          external_search_enabled: true,
          public_visitor_search_enabled: true,
          public_fetch_enabled: true,
          // Contacting owners is not decided here: keep whatever the region already has (off for a new region).
          provider_outreach_enabled: current?.provider_outreach_enabled ?? false,
          permitted_outreach_channels: current?.permitted_outreach_channels ?? [],
          direct_contact_release_enabled: current?.direct_contact_release_enabled ?? false,
          referral_fees_enabled: false,
          sensitive_filters_enabled: false,
          prohibited_search_terms: current?.prohibited_search_terms ?? [],
          lawful_basis_note: current?.lawful_basis_note ?? "",
          privacy_notice_url: current?.privacy_notice_url ?? null,
          sender_legal_entity: current?.sender_legal_entity ?? "Zoiko Realty Group Inc.",
          lead_protection_days: current?.lead_protection_days ?? null,
          terms_version: current?.terms_version ?? "1",
        }),
      });
      setMessage({ tone: "ok", text: `Search of other sources is now ${on ? "ON" : "OFF"} for ${region}.` });
      await load();
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof ApiError ? err.message : "Could not change the region" });
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-sm text-slate-500">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading…
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {message && (
        <p
          role="status"
          className={`rounded-xl px-3 py-2 text-sm ${message.tone === "ok" ? "bg-emerald-50 text-emerald-800" : "bg-red-50 text-red-700"}`}
        >
          {message.text}
        </p>
      )}

      <section className={CARD}>
        <h2 className="font-heading text-base font-bold text-primary-900 dark:text-white">1. Main switches</h2>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">Both must be on for visitors to see rooms from other sources.</p>
        <div className="mt-3 space-y-2">
          {SEARCH_FLAGS.map((name) => (
            <div key={name} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 p-3 text-sm dark:bg-slate-800">
              <p className="font-mono text-xs font-semibold text-slate-800 dark:text-slate-100">
                {name} — <span className={flagOn(name) ? "text-emerald-700" : "text-amber-700"}>{flagOn(name) ? "on" : "off"}</span>
              </p>
              <Button size="sm" variant={flagOn(name) ? "outline" : "primary"} disabled={busy || !flags.some((f) => f.name === name)} onClick={() => toggleFlag(name, !flagOn(name))}>
                {flagOn(name) ? "Turn off" : "Turn on"}
              </Button>
            </div>
          ))}
        </div>
      </section>

      <section className={CARD}>
        <h2 className="font-heading text-base font-bold text-primary-900 dark:text-white">2. Region</h2>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <select value={region} onChange={(e) => setRegion(e.target.value)} className={INPUT} aria-label="Region">
            {regions.map((code) => (
              <option key={code} value={code}>
                {REGIONS[code] ? `${code} — ${REGIONS[code]}` : code}
              </option>
            ))}
          </select>
          <span
            className={`rounded-full px-2.5 py-1 text-xs font-bold ${
              searchOn && switchesOn ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"
            }`}
          >
            {searchOn && switchesOn
              ? "Visitors can search"
              : searchOn
                ? "Region is on — main switches are off"
                : "Search is off for this region"}
          </span>
          <Button disabled={busy} variant={searchOn ? "outline" : "primary"} onClick={() => setRegionSearch(!searchOn)}>
            {busy ? "Saving…" : searchOn ? `Turn off ${region}` : `Turn on ${region}`}
          </Button>
        </div>
        {current && (
          <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
            Current: v{current.version} · {current.status}
            {current.approved_by ? ` · approved by ${current.approved_by}` : ""} · contacting owners{" "}
            {current.provider_outreach_enabled ? "ON (unchanged by this page)" : "off"}
          </p>
        )}
      </section>
    </div>
  );
}
