"use client";

import { useState } from "react";
import { PencilLine } from "lucide-react";
import { SheetOption } from "@/components/app/discovery/RoomCard";
import { STAY_OPTIONS } from "@/lib/app/discovery-search";
import { MAX_STAY_MONTHS, STAY_VALUES, validStayMonths } from "@/lib/find-a-room-filters";
import { cn } from "@/lib/utils";

const isQuick = (m: number) => (STAY_VALUES as readonly number[]).includes(m);

/**
 * "How long will you stay?": the quick choices, plus a box to type any number of
 * months (1 to 60) when none of them fits.
 */
export function StayChooser({ value, onChange }: { value: number; onChange: (months: number) => void }) {
  const [text, setText] = useState(isQuick(value) ? "" : String(value));
  const [touched, setTouched] = useState(false);
  const typed = validStayMonths(text.trim());
  const customOn = !isQuick(value);
  const showError = touched && text.trim() !== "" && !typed;

  function applyTyped() {
    setTouched(true);
    if (typed) onChange(typed);
  }

  return (
    <div>
      <div role="radiogroup" aria-label="Length of stay">
        {STAY_OPTIONS.map((o) => (
          <SheetOption key={o.value} label={o.label} hint={o.hint} selected={value === o.value} onClick={() => onChange(o.value)} />
        ))}
      </div>

      <div
        className={cn(
          "mt-3 rounded-2xl border p-3",
          customOn ? "border-primary-500 bg-primary-50 dark:border-primary-400 dark:bg-primary-500/15" : "border-slate-200 dark:border-white/15"
        )}
      >
        <label htmlFor="stay-months" className="flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-slate-100">
          <PencilLine aria-hidden="true" className="h-4 w-4 text-primary-700 dark:text-primary-300" />
          Enter your own
        </label>
        <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">Any whole number of months, from 1 to {MAX_STAY_MONTHS}.</p>
        <div className="mt-2 flex items-center gap-2">
          <div
            className={cn(
              "flex h-11 min-w-0 flex-1 items-center rounded-xl border bg-white px-3 focus-within:border-primary-500 dark:bg-slate-900",
              showError ? "border-accent-500" : "border-slate-200 dark:border-white/15"
            )}
          >
            <input
              id="stay-months"
              inputMode="numeric"
              pattern="[0-9]*"
              maxLength={2}
              enterKeyHint="done"
              placeholder="e.g. 7"
              value={text}
              aria-invalid={showError}
              aria-describedby={showError ? "stay-months-error" : undefined}
              onChange={(e) => {
                setText(e.target.value.replace(/\D/g, "").slice(0, 2));
                setTouched(false);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  applyTyped();
                }
              }}
              className="min-w-0 flex-1 bg-transparent text-base text-slate-800 outline-none placeholder:text-slate-400 dark:text-white"
            />
            <span className="shrink-0 text-sm text-slate-500 dark:text-slate-400">{typed === 1 ? "month" : "months"}</span>
          </div>
          <button
            type="button"
            onClick={applyTyped}
            disabled={!text.trim()}
            className="h-11 shrink-0 rounded-xl bg-primary-700 px-4 text-sm font-semibold text-white transition-colors hover:bg-primary-800 disabled:opacity-40 dark:bg-primary-500"
          >
            Use
          </button>
        </div>
        {showError && (
          <p id="stay-months-error" role="alert" className="mt-1.5 text-xs font-medium text-accent-600 dark:text-accent-400">
            Enter a number from 1 to {MAX_STAY_MONTHS}.
          </p>
        )}
      </div>
    </div>
  );
}
