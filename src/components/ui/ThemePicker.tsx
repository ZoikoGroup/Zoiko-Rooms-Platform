"use client";

import { useSyncExternalStore } from "react";
import { Monitor, Moon, Sun } from "lucide-react";
import { getThemePreference, setThemePreference, THEME_UPDATED_EVENT, type ThemePreference } from "@/lib/theme";
import { cn } from "@/lib/utils";

const OPTIONS = [
  { key: "light", label: "Light", icon: Sun },
  { key: "dark", label: "Dark", icon: Moon },
  { key: "system", label: "System", icon: Monitor },
] as const;

function subscribe(onChange: () => void) {
  window.addEventListener(THEME_UPDATED_EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(THEME_UPDATED_EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/** Light / Dark / System choice. "System" follows the phone's or computer's setting. */
export function ThemePicker({
  className,
  compact = false,
  t = (text) => text,
}: {
  className?: string;
  /** Smaller buttons, for menus. */
  compact?: boolean;
  t?: (text: string) => string;
}) {
  const pref = useSyncExternalStore<ThemePreference>(subscribe, getThemePreference, () => "light");

  return (
    <div
      role="radiogroup"
      aria-label={t("Theme")}
      className={cn("grid grid-cols-3 gap-1 rounded-2xl bg-slate-100 p-1 dark:bg-white/10", compact && "rounded-xl", className)}
    >
      {OPTIONS.map(({ key, label, icon: Icon }) => {
        const on = pref === key;
        return (
          <button
            key={key}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => setThemePreference(key)}
            className={cn(
              "flex items-center justify-center gap-1.5 rounded-xl font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-400",
              compact ? "rounded-lg px-1 py-1.5 text-xs" : "px-2 py-2.5 text-sm",
              on ? "bg-white text-primary-700 shadow-sm dark:bg-slate-800 dark:text-white" : "text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
            )}
          >
            <Icon aria-hidden="true" className={compact ? "h-3.5 w-3.5" : "h-4 w-4"} />
            {t(label)}
          </button>
        );
      })}
    </div>
  );
}
