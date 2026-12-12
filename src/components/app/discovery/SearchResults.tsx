"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ArrowRight, CalendarDays, ChevronDown, LocateFixed, MapPin, Search, SearchX, SlidersHorizontal, X } from "lucide-react";
import { AppButton, AppEmpty, AppError, AppLoading, BackButton } from "@/components/app/ui";
import { BottomSheet, RoomCard, SheetOption } from "@/components/app/discovery/RoomCard";
import { MoveInField } from "@/components/app/discovery/MoveInField";
import { StayChooser } from "@/components/app/discovery/StayChooser";
import { useSavedRooms } from "@/components/app/discovery/useSavedRooms";
import { useNearMe } from "@/components/app/discovery/useNearMe";
import { distanceLabel, splitNearMe } from "@/lib/app/near-me";
import {
  ACCESSIBILITY_VALUES,
  AMENITY_VALUES,
  applyFiltersToParams,
  BATHROOM_VALUES,
  defaultFilters,
  filtersFromParams,
  type RoomFilters,
} from "@/lib/find-a-room-filters";
import { dominantCurrency, priceStepsFor } from "@/lib/find-a-room-search";
import { activeFilterCount, searchRooms, shortDate, stayLabel } from "@/lib/app/discovery-search";
import { loadDiscoveryData, type DiscoveryData } from "@/lib/app/discovery-api";
import { ExternalRoomSuggestions } from "@/components/user/ExternalRoomSuggestions";
import { getCurrentUser } from "@/lib/user-auth";
import { errorMessage } from "@/lib/user-api";
import { cn, formatCurrency, todayIsoDate } from "@/lib/utils";

type Sheet = null | "filters" | "price" | "type" | "dates";

const SORTS: { value: RoomFilters["sortBy"]; label: string }[] = [
  { value: "best", label: "Best match" },
  { value: "plow", label: "Price, low to high" },
  { value: "phigh", label: "Price, high to low" },
  { value: "soon", label: "Available soonest" },
];

/**
 * Screen 5 "Search results". `public` = the signed-out /find-a-room page; rooms then
 * open on /listings/{id}. The filters live in the address, exactly like the website.
 */
export function SearchResults({ variant = "account" }: { variant?: "account" | "public" }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const today = todayIsoDate();
  const filters = useMemo(() => filtersFromParams(params, today), [params, today]);
  const detailBase = variant === "public" ? "/listings" : "/account/rent";

  const [data, setData] = useState<DiscoveryData | null>(null);
  const [error, setError] = useState("");
  const [sheet, setSheet] = useState<Sheet>(null);
  const [queryInput, setQueryInput] = useState(filters.city);
  const [draft, setDraft] = useState<RoomFilters>(filters);
  // The place the OTHER sources (RentCast) are asked about. Same rule as the website: it changes only when the visitor
  // presses Search or taps "Search other sources", never on half-typed words, because each place costs a source request.
  const [externalCity, setExternalCity] = useState(filters.city);
  const { saved, toggle, error: saveError } = useSavedRooms();
  const nearMe = useNearMe({ lookUpTown: variant === "account" });

  const load = useCallback(async () => {
    setError("");
    setData(null);
    try {
      const signedIn = variant === "account" || (await getCurrentUser()) !== null;
      setData(await loadDiscoveryData(signedIn));
    } catch (err) {
      setError(errorMessage(err, "Couldn't load rooms. Check your connection and try again."));
    }
  }, [variant]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => setQueryInput(filters.city), [filters.city]);

  const update = useCallback(
    (next: RoomFilters) => {
      const qs = applyFiltersToParams(new URLSearchParams(params.toString()), next, today).toString();
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    },
    [params, pathname, router, today],
  );

  const priceCurrency = useMemo(() => {
    if (!data) return "GBP";
    if (data.visitorCurrency && data.rates?.[data.visitorCurrency]) return data.visitorCurrency;
    const q = filters.city.trim().toLowerCase();
    const inPlace = q ? data.rooms.filter((r) => r.city.toLowerCase().includes(q) || r.area.toLowerCase().includes(q)) : [];
    return dominantCurrency(inPlace.length ? inPlace : data.rooms, "GBP");
  }, [data, filters.city]);

  const results = useMemo(
    () => (data ? searchRooms(data.rooms, filters, { priceCurrency, rates: data.rates, today }) : []),
    [data, filters, priceCurrency, today],
  );

  // Location allowed: rooms near the person first (nearest first), then all the others.
  // Only for the default "Best match" order without a typed place; a chosen sort or
  // place always wins.
  const nearSplit = useMemo(() => {
    if (!nearMe.coords || filters.sortBy !== "best" || filters.city.trim()) return null;
    return splitNearMe(results, nearMe.coords, nearMe.place);
  }, [results, nearMe.coords, nearMe.place, filters.sortBy, filters.city]);

  // One choice per room type, whatever its capitals ("Private Room" and "Private room" are one).
  const roomTypes = useMemo(() => {
    const byKey = new Map<string, string>();
    for (const r of data?.rooms ?? []) {
      const t = (r.roomType || "").trim();
      if (t && !byKey.has(t.toLowerCase())) byKey.set(t.toLowerCase(), t);
    }
    return [...byKey.values()].sort((a, b) => a.localeCompare(b));
  }, [data]);

  const openSheet = (s: Sheet) => {
    setDraft(filters);
    setSheet(s);
  };
  const applyDraft = () => {
    update(draft);
    setSheet(null);
  };

  const noteFor = (r: (typeof results)[number]) =>
    data?.appliedIds.has(r.listingId)
      ? "Applied"
      : r.roomState === "offer"
        ? "Under offer"
        : r.applicationsState === "closed"
          ? "Applications closed"
          : undefined;

  const filterCount = activeFilterCount(filters);
  const dateText = `${filters.moveIn === today ? "Now" : shortDate(filters.moveIn)}`;

  return (
    <div className="app-screen min-h-full bg-white dark:bg-slate-950">
      <header className="sticky top-0 z-20 space-y-2 border-b border-slate-100 bg-white px-4 pt-3 pb-3 dark:border-white/10 dark:bg-slate-950">
        <div className="flex items-center gap-1">
          <BackButton to={variant === "public" ? undefined : "/account"} />
          <form
            className="flex h-10 min-w-0 flex-1 items-center gap-2 rounded-xl border border-slate-200 px-3 dark:border-white/15"
            onSubmit={(e) => {
              e.preventDefault();
              const q = queryInput.trim().slice(0, 120);
              setExternalCity(q);
              update({ ...filters, city: q });
            }}
          >
            <Search className="h-4 w-4 shrink-0 text-slate-400" />
            <input
              value={queryInput}
              onChange={(e) => setQueryInput(e.target.value)}
              placeholder="City, neighbourhood, or address"
              aria-label="Search rooms by place"
              enterKeyHint="search"
              className="min-w-0 flex-1 bg-transparent text-sm text-slate-800 outline-none placeholder:text-slate-400 dark:text-white"
            />
            {queryInput && (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => {
                  setQueryInput("");
                  setExternalCity("");
                  update({ ...filters, city: "" });
                }}
                className="text-accent-600"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </form>
        </div>
        <button
          type="button"
          onClick={() => openSheet("dates")}
          className="flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 dark:border-white/15 dark:text-slate-300"
        >
          <CalendarDays className="h-3.5 w-3.5" />
          {dateText}
          <ArrowRight className="h-3 w-3" />
          {stayLabel(filters.stayMonths)}
        </button>
        <div className="flex gap-2">
          <Pill onClick={() => openSheet("filters")} active={filterCount > 0}>
            <SlidersHorizontal className="h-3.5 w-3.5" /> Filters{filterCount > 0 ? ` (${filterCount})` : ""}
          </Pill>
          <Pill onClick={() => openSheet("price")} active={filters.price !== "all"}>
            {filters.price !== "all" ? `Up to ${formatCurrency(Number(filters.price), priceCurrency)}` : "Price"}
            <ChevronDown className="h-3.5 w-3.5" />
          </Pill>
          <Pill onClick={() => openSheet("type")} active={filters.roomType !== "all"}>
            {filters.roomType !== "all" ? filters.roomType : "Room type"}
            <ChevronDown className="h-3.5 w-3.5" />
          </Pill>
        </div>
      </header>

      <div className="px-4 pt-3 pb-24">
        {error ? (
          <AppError message={error} onRetry={load} />
        ) : !data ? (
          <AppLoading label="Finding verified rooms…" />
        ) : (
          <>
            <div className="mb-3 flex items-center justify-between gap-2">
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400" aria-live="polite">
                {results.length} verified {results.length === 1 ? "room" : "rooms"}
              </p>
              {!nearMe.coords && (nearMe.state === "idle" || nearMe.state === "locating") && !filters.city.trim() && (
                <button
                  type="button"
                  onClick={nearMe.locate}
                  disabled={nearMe.state === "locating"}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-primary-700 disabled:opacity-60 dark:text-primary-200"
                >
                  <LocateFixed className="h-3.5 w-3.5" />
                  {nearMe.state === "locating" ? "Finding you…" : "Show rooms near me"}
                </button>
              )}
            </div>
            {saveError && <p className="mb-3 text-xs text-accent-600">{saveError}</p>}
            {results.length === 0 ? (
              <AppEmpty
                tight={filters.city.trim().length >= 3}
                icon={<SearchX />}
                title="No rooms match yet"
                text="Try another place, a later move-in date, or fewer filters."
                action={
                  <AppButton tone="outline" onClick={() => update({ ...defaultFilters(today), city: filters.city })}>
                    Clear filters
                  </AppButton>
                }
              />
            ) : (
              <div className="space-y-3">
                {nearSplit && (
                  <SectionTitle icon={<MapPin className="h-4 w-4" />}>
                    {nearSplit.near.length > 0
                      ? `Near you${nearMe.place ? ` in ${nearMe.place.locality}` : ""} · ${nearSplit.near.length} ${nearSplit.near.length === 1 ? "room" : "rooms"}`
                      : "No verified rooms near you yet"}
                  </SectionTitle>
                )}
                {(nearSplit ? nearSplit.near : []).map((r) => (
                  <RoomCard
                    key={r.id}
                    href={`${detailBase}/${encodeURIComponent(r.listingId)}`}
                    title={r.title}
                    photo={r.photos[0]}
                    rent={r.monthlyRent}
                    currency={r.currency}
                    minStayMonths={r.minStayMonths}
                    distance={distanceLabel(r.distanceKm, r.city || nearMe.place?.locality)}
                    note={noteFor(r)}
                    saved={!!saved?.has(r.listingId)}
                    onToggleSave={saved === undefined ? undefined : () => toggle(r.listingId)}
                  />
                ))}
                {nearSplit && nearSplit.rest.length > 0 && <SectionTitle>{nearSplit.near.length > 0 ? "More verified rooms" : "Other verified rooms"}</SectionTitle>}
                {(nearSplit ? nearSplit.rest : results).map((r) => (
                  <RoomCard
                    key={r.id}
                    href={`${detailBase}/${encodeURIComponent(r.listingId)}`}
                    title={r.title}
                    photo={r.photos[0]}
                    rent={r.monthlyRent}
                    currency={r.currency}
                    minStayMonths={r.minStayMonths}
                    note={noteFor(r)}
                    saved={!!saved?.has(r.listingId)}
                    onToggleSave={saved === undefined ? undefined : () => toggle(r.listingId)}
                  />
                ))}
              </div>
            )}

            {/* The same external-rooms search the website shows (RentCast etc.), so a phone sees what a desktop sees. */}
            {filters.city.trim().length >= 3 &&
              filters.city.trim().toLowerCase() !== externalCity.trim().toLowerCase() && (
                <div className="mt-5 flex justify-center">
                  <AppButton tone="outline" onClick={() => setExternalCity(filters.city.trim())}>
                    Search other sources for &ldquo;{filters.city.trim()}&rdquo;
                  </AppButton>
                </div>
              )}
            <ExternalRoomSuggestions compact city={externalCity} displayCurrency={priceCurrency} rates={data.rates} />
          </>
        )}
      </div>

      <BottomSheet open={sheet === "dates"} title="Move-in and stay" onClose={() => setSheet(null)} footer={<AppButton onClick={applyDraft}>Show rooms</AppButton>}>
        <MoveInField value={draft.moveIn} min={today} onChange={(v) => setDraft({ ...draft, moveIn: v || today })} />
        <div className="mt-5 text-sm font-bold text-slate-800 dark:text-white">Length of stay</div>
        <div className="mt-1">
          <StayChooser value={draft.stayMonths} onChange={(m) => setDraft({ ...draft, stayMonths: m })} />
        </div>
      </BottomSheet>

      <BottomSheet open={sheet === "price"} title="Monthly rent" onClose={() => setSheet(null)} footer={<AppButton onClick={applyDraft}>Show rooms</AppButton>}>
        <SheetOption label="Any price" selected={draft.price === "all"} onClick={() => setDraft({ ...draft, price: "all" })} />
        {priceStepsFor(priceCurrency).map((v) => (
          <SheetOption
            key={v}
            label={`Up to ${formatCurrency(v, priceCurrency)}`}
            selected={draft.price === String(v)}
            onClick={() => setDraft({ ...draft, price: String(v) })}
          />
        ))}
      </BottomSheet>

      <BottomSheet open={sheet === "type"} title="Room type" onClose={() => setSheet(null)} footer={<AppButton onClick={applyDraft}>Show rooms</AppButton>}>
        <SheetOption label="Any room type" selected={draft.roomType === "all"} onClick={() => setDraft({ ...draft, roomType: "all" })} />
        {roomTypes.map((t) => (
          <SheetOption key={t} label={t} selected={draft.roomType.toLowerCase() === t.toLowerCase()} onClick={() => setDraft({ ...draft, roomType: t })} />
        ))}
      </BottomSheet>

      <BottomSheet
        open={sheet === "filters"}
        title="Filters"
        onClose={() => setSheet(null)}
        footer={
          <div className="flex gap-3">
            <AppButton
              tone="outline"
              onClick={() =>
                setDraft({ ...draft, furnished: "all", availability: "all", sortBy: "best", bathrooms: [], amenities: [], accessibility: [] })
              }
            >
              Clear
            </AppButton>
            <AppButton onClick={applyDraft}>Show rooms</AppButton>
          </div>
        }
      >
        <SheetGroup title="Sort by">
          {SORTS.map((s) => (
            <SheetOption key={s.value} label={s.label} selected={draft.sortBy === s.value} onClick={() => setDraft({ ...draft, sortBy: s.value })} />
          ))}
        </SheetGroup>
        <SheetGroup title="Availability">
          <SheetOption label="Any" selected={draft.availability !== "date"} onClick={() => setDraft({ ...draft, availability: "all" })} />
          <SheetOption label="Free by my move-in date" selected={draft.availability === "date"} onClick={() => setDraft({ ...draft, availability: "date" })} />
        </SheetGroup>
        <SheetGroup title="Furnishing">
          {(
            [
              ["all", "Any"],
              ["yes", "Furnished"],
              ["part", "Part furnished"],
              ["no", "Unfurnished"],
            ] as const
          ).map(([v, l]) => (
            <SheetOption key={v} label={l} selected={draft.furnished === v} onClick={() => setDraft({ ...draft, furnished: v })} />
          ))}
        </SheetGroup>
        <SheetGroup title="Bathroom">
          {BATHROOM_VALUES.map((v) => (
            <SheetOption key={v} multi label={v} selected={draft.bathrooms.includes(v)} onClick={() => setDraft({ ...draft, bathrooms: toggleIn(draft.bathrooms, v) })} />
          ))}
        </SheetGroup>
        <SheetGroup title="Amenities">
          {AMENITY_VALUES.map((v) => (
            <SheetOption key={v} multi label={v} selected={draft.amenities.includes(v)} onClick={() => setDraft({ ...draft, amenities: toggleIn(draft.amenities, v) })} />
          ))}
        </SheetGroup>
        <SheetGroup title="Accessibility">
          {ACCESSIBILITY_VALUES.map((v) => (
            <SheetOption
              key={v}
              multi
              label={v}
              selected={draft.accessibility.includes(v)}
              onClick={() => setDraft({ ...draft, accessibility: toggleIn(draft.accessibility, v) })}
            />
          ))}
        </SheetGroup>
      </BottomSheet>
    </div>
  );
}

function toggleIn(list: string[], v: string) {
  return list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
}

function Pill({ children, onClick, active }: { children: React.ReactNode; onClick: () => void; active?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "inline-flex min-w-0 items-center gap-1 truncate rounded-full border px-3 py-1.5 text-xs font-semibold",
        active ? "border-primary-700 bg-primary-50 text-primary-700 dark:bg-primary-500/20 dark:text-white" : "border-slate-200 text-slate-600 dark:border-white/15 dark:text-slate-300",
      )}
    >
      {children}
    </button>
  );
}

function SectionTitle({ children, icon }: { children: React.ReactNode; icon?: React.ReactNode }) {
  return (
    <h2 className="flex items-center gap-1.5 pt-1 text-sm font-bold text-primary-700 dark:text-white">
      {icon}
      {children}
    </h2>
  );
}

function SheetGroup({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-b border-slate-100 py-2 last:border-0 dark:border-white/10">
      <div className="pt-1 text-sm font-bold text-slate-800 dark:text-white">{title}</div>
      {children}
    </div>
  );
}
