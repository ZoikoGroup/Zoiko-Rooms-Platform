"use client";

import Link from "next/link";
import { useEffect } from "react";
import { Heart, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { Chip, formatMoney } from "@/components/app/ui";

export function HeartButton({
  saved,
  onToggle,
  className,
  size = "md",
}: {
  saved: boolean;
  onToggle: () => void;
  className?: string;
  size?: "md" | "lg";
}) {
  return (
    <button
      type="button"
      aria-label={saved ? "Remove from saved rooms" : "Save this room"}
      aria-pressed={saved}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onToggle();
      }}
      className={cn(
        "flex items-center justify-center rounded-full bg-white/95 text-accent-600 shadow-sm backdrop-blur dark:bg-slate-900/90",
        size === "lg" ? "h-10 w-10" : "h-8 w-8",
        className,
      )}
    >
      <Heart className={cn(size === "lg" ? "h-5 w-5" : "h-4 w-4", saved && "fill-current")} />
    </button>
  );
}

/** A result in the design's search list: photo with a heart, title, £/month, minimum stay, checks. */
export function RoomCard({
  href,
  title,
  photo,
  rent,
  currency,
  minStayMonths,
  note,
  distance,
  saved,
  onToggleSave,
}: {
  href: string;
  title: string;
  photo?: string;
  rent: number;
  currency: string;
  minStayMonths: number;
  /** e.g. "Under offer", "Applications closed", "Applied". */
  note?: string;
  /** e.g. "3 km away", for rooms near the person. */
  distance?: string;
  saved?: boolean;
  onToggleSave?: () => void;
}) {
  return (
    <Link href={href} className="block overflow-hidden rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
      <div className="relative aspect-[16/9] bg-slate-100 dark:bg-white/5">
        {photo && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={photo} alt="" loading="lazy" className="h-full w-full object-cover" />
        )}
        {onToggleSave && <HeartButton saved={!!saved} onToggle={onToggleSave} className="absolute right-2.5 top-2.5" />}
        {note && (
          <span className="absolute left-2.5 top-2.5 rounded-full bg-white/95 px-2 py-0.5 text-[11px] font-semibold text-primary-700 shadow-sm dark:bg-slate-900/90 dark:text-white">
            {note}
          </span>
        )}
      </div>
      <div className="p-3">
        <div className="truncate text-sm font-semibold text-slate-800 dark:text-white">{title}</div>
        <div className="mt-0.5 text-sm">
          <span className="font-bold text-primary-700 dark:text-white">{formatMoney(rent, currency)}</span>
          <span className="text-slate-500 dark:text-slate-400"> / month</span>
        </div>
        <div className="text-xs text-slate-500 dark:text-slate-400">
          Minimum {minStayMonths} {minStayMonths === 1 ? "month" : "months"}
          {distance && <span className="font-semibold text-primary-700 dark:text-primary-200"> · {distance}</span>}
        </div>
        {/* Every published room passed all three checks (see RoomPassport). */}
        <div className="mt-2 flex flex-wrap gap-1.5">
          <Chip>Verified</Chip>
          <Chip>Property</Chip>
          <Chip>Authority</Chip>
        </div>
      </div>
    </Link>
  );
}

/** Slide-up panel for the Filters / Price / Room type choices. */
export function BottomSheet({
  open,
  title,
  onClose,
  children,
  footer,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  footer?: React.ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end" role="dialog" aria-modal="true" aria-label={title}>
      <button type="button" aria-label="Close" className="absolute inset-0 bg-slate-900/40" onClick={onClose} />
      <div className="animate-sheet-up relative max-h-[85vh] w-full overflow-y-auto rounded-t-3xl bg-white pb-[env(safe-area-inset-bottom)] shadow-2xl dark:bg-slate-900">
        <div className="sticky top-0 z-10 bg-white dark:bg-slate-900">
          <span aria-hidden="true" className="mx-auto mt-2 block h-1 w-10 rounded-full bg-slate-200 dark:bg-white/20" />
        </div>
        <div className="sticky top-3 z-10 flex items-center justify-between border-b border-slate-100 bg-white px-4 pb-3 pt-1 dark:border-white/10 dark:bg-slate-900">
          <h2 className="text-base font-bold text-primary-700 dark:text-white">{title}</h2>
          <button type="button" aria-label="Close" onClick={onClose} className="flex h-9 w-9 items-center justify-center rounded-full text-slate-500 hover:bg-slate-100 dark:hover:bg-white/10">
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="px-4 py-3">{children}</div>
        {footer && <div className="zr-bottom-bar sticky bottom-0 border-t border-slate-100 bg-white px-4 py-3 dark:border-white/10 dark:bg-slate-900">{footer}</div>}
      </div>
    </div>
  );
}

/** One choice in a sheet: radio or checkbox look. */
export function SheetOption({
  label,
  hint,
  selected,
  onClick,
  multi = false,
}: {
  label: string;
  /** Optional second line ("A full year"). */
  hint?: string;
  selected: boolean;
  onClick: () => void;
  multi?: boolean;
}) {
  return (
    <button
      type="button"
      role={multi ? "checkbox" : "radio"}
      aria-checked={selected}
      onClick={onClick}
      className={cn(
        "flex w-full items-center justify-between gap-3 text-left text-sm text-slate-700 dark:text-slate-200",
        hint ? "-mx-2 my-0.5 w-[calc(100%+1rem)] rounded-xl px-2 py-2.5" : "py-3",
        hint && selected && "bg-primary-50 dark:bg-primary-500/15",
      )}
    >
      {hint ? (
        <span className="min-w-0">
          <span className={cn("block font-semibold", selected ? "text-primary-700 dark:text-white" : "text-slate-800 dark:text-slate-100")}>{label}</span>
          <span className="block text-xs text-slate-500 dark:text-slate-400">{hint}</span>
        </span>
      ) : (
        label
      )}
      <span
        className={cn(
          "flex h-5 w-5 items-center justify-center border-2",
          multi ? "rounded-md" : "rounded-full",
          selected ? "border-primary-700 bg-primary-700" : "border-slate-300 dark:border-white/30",
        )}
      >
        {selected && <span className={cn("bg-white", multi ? "h-2 w-2 rounded-sm" : "h-2 w-2 rounded-full")} />}
      </span>
    </button>
  );
}
