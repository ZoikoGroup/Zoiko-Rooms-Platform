"use client";

import { useEffect } from "react";
import Link from "next/link";
import Image from "next/image";
import { Logo } from "@/components/ui/Logo";
import { BackButton } from "@/components/app/ui";
import { getTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";

const TABS = [
  { key: "login", label: "Sign in", href: "/account/login" },
  { key: "register", label: "Register", href: "/account/register" },
] as const;

/**
 * App-view frame for the sign-in pages (Sign in, Register, Reset password), in the style
 * of the client's app design: white screen, back to Welcome, the app icon and wordmark,
 * and Sign in / Register tabs. The page's own form (and all its sign-in logic) goes inside.
 */
export function AppAuthFrame({
  active,
  className,
  children,
}: {
  /** Which tab is highlighted; "none" hides the tabs (reset-password pages). */
  active: "login" | "register" | "none";
  /** Font variables the page's form relies on. */
  className?: string;
  children: React.ReactNode;
}) {
  const query = typeof window !== "undefined" ? window.location.search : "";
  // The sign-in forms are the website's light design (fixed colours), so these screens
  // stay light; the person's Light / Dark / System choice applies again after sign-in.
  useEffect(() => {
    const html = document.documentElement;
    html.setAttribute("data-theme", "light");
    return () => html.setAttribute("data-theme", getTheme());
  }, []);
  return (
    <main className={cn("flex min-h-screen flex-col bg-white dark:bg-slate-950", className)}>
      <div className="px-4 pt-3">
        <BackButton to={active === "none" ? "/account/login" : "/account/welcome"} />
      </div>
      <div className="flex flex-col items-center px-6 pt-1 pb-5">
        <Image src="/zoikorooms-icon-png.png" alt="" width={56} height={56} className="rounded-2xl shadow-md" priority />
        <div className="mt-3">
          <Logo href="/account/welcome" />
        </div>
        <p className="mt-1 text-center text-xs text-slate-500 dark:text-slate-400">Verified rooms. Clearer rental journeys.</p>
      </div>
      {active !== "none" && (
        <nav aria-label="Account" className="px-4">
          <ul className="flex gap-1 rounded-xl bg-slate-100 p-1 dark:bg-white/10">
            {TABS.map((t) => (
              <li key={t.key} className="flex-1">
                <Link
                  href={`${t.href}${query}`}
                  aria-current={active === t.key ? "page" : undefined}
                  className={cn(
                    "block rounded-lg py-2 text-center text-sm font-semibold transition-colors",
                    active === t.key ? "bg-white text-primary-700 shadow-sm dark:bg-slate-800 dark:text-white" : "text-slate-500 dark:text-slate-400",
                  )}
                >
                  {t.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      )}
      <div className="flex-1 px-5 pt-5 pb-8 [&_h1]:!text-[28px] [&_h1]:!leading-tight">{children}</div>
      <p className="px-6 pb-6 text-center text-[11px] text-slate-400">
        <a href="https://zoikorooms.com/legal/privacy-notice" className="hover:underline">
          Privacy
        </a>
        {" · "}
        <a href="https://zoikorooms.com/legal/terms-of-use" className="hover:underline">
          Terms
        </a>
        {" · "}
        <a href="https://zoikorooms.com/resources/help-center" className="hover:underline">
          Help
        </a>
      </p>
    </main>
  );
}
