"use client";

import { CalendarDays, ChevronDown } from "lucide-react";
import { shortDate } from "@/lib/app/discovery-search";
import { cn } from "@/lib/utils";

/**
 * Move-in date as the app writes dates ("18 Dec 2026"), with the phone's own calendar
 * opening on tap (limited to min/max when given).
 */
export function MoveInField({
  value,
  min,
  max,
  onChange,
  emptyLabel = "Any date",
  label = "Move-in date",
  className,
}: {
  value: string;
  min?: string;
  max?: string;
  onChange: (iso: string) => void;
  emptyLabel?: string;
  label?: string;
  className?: string;
}) {
  return (
    <label
      className={cn(
        "relative block rounded-xl border border-slate-200 bg-white px-3 py-1.5 focus-within:border-primary-500 dark:border-white/15 dark:bg-slate-900",
        className
      )}
    >
      <span className="block text-xs font-semibold text-slate-700 dark:text-slate-200">{label}</span>
      <span className="flex h-7 items-center gap-1.5">
        <CalendarDays className="h-4 w-4 shrink-0 text-slate-400" />
        <span className={cn("min-w-0 flex-1 truncate text-sm", value ? "text-slate-800 dark:text-white" : "text-slate-400")}>
          {shortDate(value) || emptyLabel}
        </span>
        <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
      </span>
      {/* The phone's own calendar opens on tap; the styled text above shows the choice. */}
      <input
        type="date"
        aria-label={label}
        value={value}
        min={min}
        max={max}
        onChange={(e) => onChange(e.target.value)}
        className="absolute inset-0 h-full w-full cursor-pointer opacity-0 dark:[color-scheme:dark]"
      />
    </label>
  );
}
