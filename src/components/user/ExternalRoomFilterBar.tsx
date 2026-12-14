"use client";

import { useMemo } from "react";
import { RoundedFilterDropdown } from "@/components/ui/RoundedFilterDropdown";
import { formatCurrency } from "@/lib/utils";
import { aboveValue, priceStepsFor } from "@/lib/find-a-room-search";
import {
  BATHROOM_CHOICES,
  BEDROOM_CHOICES,
  LISTED_CHOICES,
  NO_EXTERNAL_FILTERS,
  SIZE_CHOICES,
  hasExternalFilters,
  type ExternalFilterInput,
} from "@/lib/external-room-filters";

/**
 * The filters for external (RentCast) rooms. Separate from the Find a Room filters for Zoiko Rooms listings: it
 * offers only what an external room can be checked against (rent, type, bedrooms, bathrooms, size, how long the
 * advert has been up), so no choice here is ever ignored.
 */
export function ExternalRoomFilterBar({
  value,
  onChange,
  propertyTypes,
  states,
  city,
}: {
  value: ExternalFilterInput;
  onChange: (next: ExternalFilterInput) => void;
  propertyTypes: string[];
  /** The US states the rooms are in. The State filter and its hint show only when there is more than one. */
  states: string[];
  /** The place that was searched, for the hint. */
  city: string;
}) {
  const set = (patch: Partial<ExternalFilterInput>) => onChange({ ...value, ...patch });

  const priceOptions = useMemo(() => {
    const steps = priceStepsFor(value.priceCurrency, value.rates);
    const top = Math.max(...steps);
    const fmt = (n: number) => formatCurrency(n, value.priceCurrency);
    return [
      { value: "all", label: "Any price" },
      ...steps.map((v) => ({ value: String(v), label: `Up to ${fmt(v)}` })),
      { value: aboveValue(top), label: `Above ${fmt(top)}` },
    ];
  }, [value.priceCurrency, value.rates]);

  const stateOptions = useMemo(() => {
    const names = value.state !== "all" && !states.includes(value.state) ? [...states, value.state] : states;
    return [{ value: "all", label: "All states" }, ...names.map((t) => ({ value: t, label: t }))];
  }, [states, value.state]);

  const typeOptions = useMemo(() => {
    const names = value.propertyType !== "all" && !propertyTypes.includes(value.propertyType)
      ? [...propertyTypes, value.propertyType]
      : propertyTypes;
    return [{ value: "all", label: "Any type" }, ...names.map((t) => ({ value: t, label: t }))];
  }, [propertyTypes, value.propertyType]);

  return (
    <div
      aria-label="Filter external rooms"
      className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/40 sm:p-3.5"
    >
      <div className="grid grid-cols-2 items-end gap-x-2.5 gap-y-3 md:grid-cols-4 md:gap-3 lg:grid-cols-7">
        <RoundedFilterDropdown
          label="Price (per month)"
          value={value.price}
          onChange={(v) => set({ price: v })}
          options={priceOptions}
          size="sm"
        />
        {(states.length > 1 || value.state !== "all") && (
          <RoundedFilterDropdown
            label="State"
            align="right"
            value={value.state}
            onChange={(v) => set({ state: v })}
            options={stateOptions}
            size="sm"
          />
        )}
        <RoundedFilterDropdown
          label="Property type"
          align="right"
          value={value.propertyType}
          onChange={(v) => set({ propertyType: v })}
          options={typeOptions}
          size="sm"
        />
        <RoundedFilterDropdown
          label="Bedrooms"
          value={value.bedrooms}
          onChange={(v) => set({ bedrooms: v })}
          options={[{ value: "all", label: "Any" }, ...BEDROOM_CHOICES.map((n) => ({ value: n, label: `${n}+ beds` }))]}
          size="sm"
        />
        <RoundedFilterDropdown
          label="Bathrooms"
          align="right"
          value={value.bathrooms}
          onChange={(v) => set({ bathrooms: v })}
          options={[{ value: "all", label: "Any" }, ...BATHROOM_CHOICES.map((n) => ({ value: n, label: `${n}+ baths` }))]}
          size="sm"
        />
        <RoundedFilterDropdown
          label="Size"
          value={value.minSize}
          onChange={(v) => set({ minSize: v })}
          options={[
            { value: "all", label: "Any size" },
            ...SIZE_CHOICES.map((n) => ({ value: String(n), label: `${n.toLocaleString()}+ sq ft` })),
          ]}
          size="sm"
        />
        <RoundedFilterDropdown
          label="Listed"
          align="right"
          value={value.listed}
          onChange={(v) => set({ listed: v })}
          options={[
            { value: "all", label: "Any time" },
            ...LISTED_CHOICES.map((n) => ({ value: String(n), label: `Within ${n} days` })),
          ]}
          size="sm"
        />
        <div className="col-span-2 md:col-span-1">
        <RoundedFilterDropdown
          label="Sort by"
          value={value.sortBy}
          onChange={(v) => set({ sortBy: v as ExternalFilterInput["sortBy"] })}
          options={[
            { value: "newest", label: "Newest listed" },
            { value: "plow", label: "Price: low to high" },
            { value: "phigh", label: "Price: high to low" },
            { value: "best", label: "As found" },
          ]}
          size="sm"
        />
        </div>
      </div>
      {states.length > 1 && (
        <p className="mt-3 text-xs text-slate-600 dark:text-slate-400">
          {city.trim() || "This place"} exists in {states.length} states ({states.join(", ")}). Choose a state above to
          see only those rooms.
        </p>
      )}
      {hasExternalFilters(value) && (
        <button
          type="button"
          onClick={() => onChange({ ...value, ...NO_EXTERNAL_FILTERS })}
          className="mt-3 text-xs font-bold text-[#0E2F73] underline dark:text-blue-300"
        >
          Clear external filters
        </button>
      )}
    </div>
  );
}
