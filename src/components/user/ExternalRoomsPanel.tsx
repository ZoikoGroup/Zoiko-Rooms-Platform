"use client";

import { ExternalRoomSuggestions, type ExternalPin } from "@/components/user/ExternalRoomSuggestions";

/**
 * The external (RentCast etc.) rooms block, shared by EVERY Find a Room layout: the desktop/tablet page
 * (RentBrowser) and the phone / Android app screen (SearchResults). Both layouts render this one component, so a
 * visitor sees the same external rooms whatever the device, and a change here reaches all of them.
 *
 * Source requests are spent per place, so the place only changes when the visitor presses Search, picks a recent
 * search or area, arrives with a place in the address, or taps the button below. Half-typed words never reach a source.
 */
export function ExternalRoomsPanel({
  query,
  city,
  onSearchCity,
  displayCurrency,
  rates,
  compact = false,
  onPinsChange,
}: {
  /** Map pins of the external rooms currently shown. */
  onPinsChange?: (pins: ExternalPin[]) => void;
  /** What is typed / applied in the search box right now. */
  query: string;
  /** The place the other sources were last asked about. */
  city: string;
  /** Ask the other sources about this place. */
  onSearchCity: (city: string) => void;
  displayCurrency?: string | null;
  rates?: Record<string, number> | null;
  /** The phone layout: compact heading, no card-in-a-card, filters folded behind a button. */
  compact?: boolean;
}) {
  const typed = query.trim();
  const canOffer = typed.length >= 3 && typed.toLowerCase() !== city.trim().toLowerCase();
  return (
    <>
      {canOffer && (
        <div className={compact ? "mt-5 flex justify-center" : undefined}>
          <button
            type="button"
            onClick={() => onSearchCity(typed)}
            className={
              compact
                ? "w-full max-w-xs rounded-xl border border-slate-300 px-4 py-3 text-sm font-semibold text-primary-700 dark:border-white/20 dark:text-white"
                : "mt-6 rounded-xl border border-slate-200 bg-white px-5 py-2.5 text-xs font-bold text-[#0E2F73] hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-blue-300"
            }
          >
            Search other sources for &ldquo;{typed}&rdquo;
          </button>
        </div>
      )}
      <ExternalRoomSuggestions onPinsChange={onPinsChange} compact={compact} city={city} displayCurrency={displayCurrency} rates={rates ?? null} />
    </>
  );
}
