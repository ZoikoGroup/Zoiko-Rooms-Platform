"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Activity, Bookmark, Heart, Home, LayoutDashboard, MessageSquare, Search, UserRound } from "lucide-react";
import { cn } from "@/lib/utils";
import { LISTER_TABS, RENTER_TABS, readTabMode, selectedTabKey, tabModeForPath, writeTabMode, type AppTabMode } from "@/lib/app-view";

const ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  home: Home,
  search: Search,
  saved: Heart,
  messages: MessageSquare,
  account: UserRound,
  dashboard: LayoutDashboard,
  listings: Bookmark,
  activity: Activity,
};

/** Keeps the renter / lister tab set in step with the page (shared pages keep the last one). */
export function useTabMode(): AppTabMode {
  const pathname = usePathname() ?? "/account";
  const [mode, setMode] = useState<AppTabMode>("renter");
  useEffect(() => {
    const forced = tabModeForPath(pathname);
    const next = forced ?? readTabMode();
    if (forced) writeTabMode(forced);
    setMode(next);
  }, [pathname]);
  return mode;
}

/**
 * Bottom tab bar for app view in a phone browser. Inside the Android app the native
 * tab bar (TabBar.java, same tabs) is used instead, so this is not drawn there.
 */
export function AppTabBar() {
  const pathname = usePathname() ?? "/account";
  const mode = useTabMode();
  const tabs = mode === "lister" ? LISTER_TABS : RENTER_TABS;
  const selected = selectedTabKey(pathname, mode);
  return (
    <nav
      aria-label="Main"
      className="fixed inset-x-0 bottom-0 z-40 border-t border-slate-200 bg-white pb-[env(safe-area-inset-bottom)] dark:border-white/10 dark:bg-slate-950"
    >
      <ul className="mx-auto flex max-w-lg">
        {tabs.map((t) => {
          const Icon = ICONS[t.key] ?? Home;
          const on = selected === t.key;
          return (
            <li key={t.key} className="flex-1">
              <Link
                href={t.href}
                aria-current={on ? "page" : undefined}
                className={cn(
                  "flex h-14 flex-col items-center justify-center gap-0.5 text-[10px]",
                  on ? "font-bold text-primary-700 dark:text-white" : "text-slate-500 dark:text-slate-400",
                )}
              >
                <Icon className="h-5 w-5" />
                {t.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
