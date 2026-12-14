"use client";

/**
 * Building blocks of the client's mobile-app design ("app view", see lib/app-view.ts).
 * White pages, navy headings, light bordered cards, green "verified" ticks, a navy
 * main button and a red action button. Use these on every app-view screen so the
 * screens look like one app.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Check, ChevronLeft, ChevronRight, Loader2, ShieldCheck } from "lucide-react";
import { cn } from "@/lib/utils";

// ------------------------------------------------------------------ page frame

/** A full app screen: optional header, scrolling body, optional sticky bottom bar. */
export function AppScreen({
  title,
  subtitle,
  back,
  action,
  footer,
  children,
  className,
  fill = false,
}: {
  title?: React.ReactNode;
  subtitle?: React.ReactNode;
  /** true = browser back; a string = that page. Omit for no back button. */
  back?: boolean | string;
  /** Small icon button(s) on the right of the header. */
  action?: React.ReactNode;
  /** Sticky bottom bar, e.g. <AppButton>Continue</AppButton>. */
  footer?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  /** Exactly one screen tall, content stretched (a chat: list scrolls, typing bar at the bottom). */
  fill?: boolean;
}) {
  return (
    <div
      className={cn(
        "app-screen flex flex-col bg-white dark:bg-slate-950",
        fill ? "h-[calc(100dvh-var(--zr-tabbar,0px))]" : "min-h-[calc(100dvh-var(--zr-tabbar,0px))]",
        className
      )}
    >
      {(title || back || action) && <AppHeader title={title} subtitle={subtitle} back={back} action={action} />}
      <div className={fill ? "flex min-h-0 flex-1 flex-col px-4 pb-3" : "flex-1 px-4 pb-24"}>{children}</div>
      {footer && (
        <div className="zr-bottom-bar sticky bottom-[var(--zr-tabbar,0px)] z-10 border-t border-slate-100 bg-white/95 px-4 py-3 backdrop-blur dark:border-white/10 dark:bg-slate-950/95">
          {footer}
        </div>
      )}
    </div>
  );
}

export function AppHeader({
  title,
  subtitle,
  back,
  action,
}: {
  title?: React.ReactNode;
  subtitle?: React.ReactNode;
  back?: boolean | string;
  action?: React.ReactNode;
}) {
  return (
    <header className="px-4 pt-3 pb-4">
      {/* "< Title" on one line: Back, the title beside it, the screen's own buttons on the right. */}
      <div className="flex min-h-11 items-center gap-3">
        {back && <BackButton to={typeof back === "string" ? back : undefined} />}
        {title ? (
          <h1 className="min-w-0 flex-1 truncate font-heading text-2xl font-bold leading-tight text-primary-700 dark:text-white">{title}</h1>
        ) : (
          <span className="flex-1" />
        )}
        {action && <div className="flex shrink-0 items-center gap-1">{action}</div>}
      </div>
      {subtitle && <p className="mt-2 text-sm leading-relaxed text-slate-500 dark:text-slate-400">{subtitle}</p>}
    </header>
  );
}

/**
 * The title of a website page shown in the app. App view (phones, Android app): "< Title"
 * on one line like every app screen (AppHeader). Desktop: the page's own eyebrow and title
 * styles, unchanged. Picked with CSS (html[data-appview], set before first paint).
 */
export function PageTitle({
  title,
  eyebrow,
  eyebrowClassName,
  className,
}: {
  title: React.ReactNode;
  eyebrow?: React.ReactNode;
  eyebrowClassName?: string;
  className?: string;
}) {
  return (
    <>
      {eyebrow && <div className={cn(eyebrowClassName, "zr-desktop-only")}>{eyebrow}</div>}
      <div className="flex items-center gap-3">
        <span className="zr-app-only">
          <BackButton />
        </span>
        <h1 className={cn(className, "zr-page-title")}>{title}</h1>
      </div>
    </>
  );
}

export function BackButton({ to }: { to?: string }) {
  const router = useRouter();
  return (
    <button
      type="button"
      aria-label="Back"
      onClick={() => (to ? router.push(to) : window.history.length > 1 ? router.back() : router.push("/account"))}
      className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-white text-slate-900 shadow-[0_2px_10px_rgba(15,23,42,0.14)] ring-1 ring-black/[0.03] transition active:scale-95 active:bg-slate-50 dark:bg-slate-800 dark:text-white dark:ring-white/10"
    >
      <ChevronLeft className="h-6 w-6" strokeWidth={2.25} />
    </button>
  );
}

export function IconButton({ label, onClick, children, href }: { label: string; onClick?: () => void; children: React.ReactNode; href?: string }) {
  const cls =
    "flex h-10 w-10 items-center justify-center rounded-full text-primary-700 hover:bg-slate-100 dark:text-white dark:hover:bg-white/10";
  if (href)
    return (
      <Link href={href} aria-label={label} className={cls}>
        {children}
      </Link>
    );
  return (
    <button type="button" aria-label={label} onClick={onClick} className={cls}>
      {children}
    </button>
  );
}

/** Large serif-weight hero heading used on Home, Onboarding and Role selection. */
export function AppHero({ title, subtitle, className }: { title: React.ReactNode; subtitle?: React.ReactNode; className?: string }) {
  return (
    <div className={className}>
      <h1 className="font-heading text-[28px] font-extrabold leading-[1.15] tracking-tight text-primary-700 dark:text-white">{title}</h1>
      {subtitle && <p className="mt-2 text-[15px] leading-relaxed text-slate-500 dark:text-slate-400">{subtitle}</p>}
    </div>
  );
}

export function SectionTitle({ children, action }: { children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="mt-5 mb-2 flex items-center justify-between">
      <h2 className="text-[15px] font-bold text-primary-700 dark:text-white">{children}</h2>
      {action}
    </div>
  );
}

// ------------------------------------------------------------------- surfaces

export function AppCard({ children, className, href, onClick }: { children: React.ReactNode; className?: string; href?: string; onClick?: () => void }) {
  const cls = cn(
    "block rounded-2xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] dark:border-white/10 dark:bg-slate-900",
    (href || onClick) && "transition-colors hover:bg-slate-50 active:bg-slate-100 dark:hover:bg-white/5",
    className,
  );
  if (href)
    return (
      <Link href={href} className={cls}>
        {children}
      </Link>
    );
  if (onClick)
    return (
      <button type="button" onClick={onClick} className={cn(cls, "w-full text-left")}>
        {children}
      </button>
    );
  return <div className={cls}>{children}</div>;
}

/** A row in a list: icon tile, title/subtitle, optional right side, chevron when it links. */
export function ListRow({
  icon,
  title,
  subtitle,
  right,
  href,
  onClick,
  tone = "primary",
  className,
}: {
  icon?: React.ReactNode;
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  right?: React.ReactNode;
  href?: string;
  onClick?: () => void;
  tone?: "primary" | "accent" | "success" | "neutral";
  className?: string;
}) {
  const inner = (
    <>
      {icon && <IconTile tone={tone}>{icon}</IconTile>}
      <div className="min-w-0 flex-1">
        <div className="text-sm font-semibold text-slate-800 dark:text-slate-100">{title}</div>
        {subtitle && <div className="mt-0.5 text-xs leading-snug text-slate-500 dark:text-slate-400">{subtitle}</div>}
      </div>
      {right}
      {(href || onClick) && <ChevronRight className="h-4 w-4 shrink-0 text-slate-400" />}
    </>
  );
  const cls = cn("flex w-full items-center gap-3 py-3 text-left", className);
  if (href)
    return (
      <Link href={href} className={cls}>
        {inner}
      </Link>
    );
  if (onClick)
    return (
      <button type="button" onClick={onClick} className={cls}>
        {inner}
      </button>
    );
  return <div className={cls}>{inner}</div>;
}

export function IconTile({ children, tone = "primary", size = "md" }: { children: React.ReactNode; tone?: "primary" | "accent" | "success" | "neutral"; size?: "md" | "lg" }) {
  return (
    <span
      className={cn(
        "flex shrink-0 items-center justify-center rounded-xl [&_svg]:h-5 [&_svg]:w-5",
        size === "lg" ? "h-12 w-12 [&_svg]:h-6 [&_svg]:w-6" : "h-10 w-10",
        tone === "primary" && "bg-primary-50 text-primary-700 dark:bg-primary-500/20 dark:text-primary-200",
        tone === "accent" && "bg-accent-50 text-accent-600 dark:bg-accent-500/20 dark:text-accent-300",
        tone === "success" && "bg-emerald-50 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-300",
        tone === "neutral" && "bg-slate-100 text-slate-600 dark:bg-white/10 dark:text-slate-300",
      )}
    >
      {children}
    </span>
  );
}

export function Divided({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("divide-y divide-slate-100 dark:divide-white/10", className)}>{children}</div>;
}

// -------------------------------------------------------------------- buttons

type ButtonTone = "primary" | "accent" | "outline" | "ghost";

const buttonCls = (tone: ButtonTone, full: boolean) =>
  cn(
    "inline-flex h-12 items-center justify-center gap-2 rounded-xl px-5 text-[15px] font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50",
    full && "w-full",
    tone === "primary" && "bg-primary-700 text-white hover:bg-primary-800",
    tone === "accent" && "bg-accent-600 text-white hover:bg-accent-700",
    tone === "outline" && "border border-primary-700 bg-white text-primary-700 hover:bg-primary-50 dark:border-white/30 dark:bg-transparent dark:text-white",
    tone === "ghost" && "text-primary-700 hover:bg-primary-50 dark:text-white dark:hover:bg-white/10",
  );

/** Navy main button ("Search rooms", "Continue"); tone="accent" for red actions ("Apply to rent"). */
export function AppButton({
  children,
  tone = "primary",
  full = true,
  href,
  onClick,
  type = "button",
  disabled,
  busy,
  className,
}: {
  children: React.ReactNode;
  tone?: ButtonTone;
  full?: boolean;
  href?: string;
  onClick?: () => void;
  type?: "button" | "submit";
  disabled?: boolean;
  busy?: boolean;
  className?: string;
}) {
  if (href && !disabled)
    return (
      <Link href={href} className={cn(buttonCls(tone, full), className)}>
        {children}
      </Link>
    );
  return (
    <button type={type} onClick={onClick} disabled={disabled || busy} className={cn(buttonCls(tone, full), className)}>
      {busy && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </button>
  );
}

// -------------------------------------------------------------- status pieces

/** Small green pill: "✓ Identity", "✓ Property", "✓ Authority", "Paid", "Current". */
export function Chip({ children, tone = "success", icon = true }: { children: React.ReactNode; tone?: "success" | "warning" | "neutral" | "primary" | "accent"; icon?: boolean }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold",
        tone === "success" && "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300",
        tone === "warning" && "bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300",
        tone === "neutral" && "bg-slate-100 text-slate-600 dark:bg-white/10 dark:text-slate-300",
        tone === "primary" && "bg-primary-50 text-primary-700 dark:bg-primary-500/20 dark:text-primary-200",
        tone === "accent" && "bg-accent-50 text-accent-700 dark:bg-accent-500/20 dark:text-accent-200",
      )}
    >
      {icon && tone === "success" && <CheckDot className="h-3.5 w-3.5" />}
      {children}
    </span>
  );
}

/** Solid green round tick, as in the design's verified rows and timelines. */
export function CheckDot({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-emerald-500 text-white", className)}>
      <Check className="h-[70%] w-[70%]" strokeWidth={3} />
    </span>
  );
}

/** The three verification badges under a room: Identity, Property, Authority. */
export function VerifiedBadges({ identity = true, property = true, authority = true }: { identity?: boolean; property?: boolean; authority?: boolean }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {identity && <Chip>Identity</Chip>}
      {property && <Chip>Property</Chip>}
      {authority && <Chip>Authority</Chip>}
    </div>
  );
}

export function VerifiedMark({ label = "Verified" }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-600 dark:text-emerald-300">
      <ShieldCheck className="h-4 w-4" />
      {label}
    </span>
  );
}

// ---------------------------------------------------------- steps & timelines

export type StepState = "done" | "current" | "todo";

/**
 * Numbered steps ("Apply to rent", "List a room"): a numbered circle, title, optional
 * subtitle, chevron. The current step's circle is navy; done steps show a tick.
 */
export function StepList({
  steps,
}: {
  steps: { title: React.ReactNode; subtitle?: React.ReactNode; state: StepState; onClick?: () => void; href?: string }[];
}) {
  return (
    <ol className="divide-y divide-slate-100 dark:divide-white/10">
      {steps.map((s, i) => {
        const circle = (
          <span
            className={cn(
              "flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-bold",
              s.state === "current" && "bg-primary-700 text-white",
              s.state === "done" && "bg-emerald-500 text-white",
              s.state === "todo" && "border border-slate-300 text-slate-500 dark:border-white/20 dark:text-slate-400",
            )}
          >
            {s.state === "done" ? <Check className="h-4 w-4" strokeWidth={3} /> : i + 1}
          </span>
        );
        const body = (
          <>
            {circle}
            <div className="min-w-0 flex-1">
              <div className={cn("text-sm font-semibold", s.state === "todo" ? "text-slate-600 dark:text-slate-300" : "text-slate-800 dark:text-white")}>{s.title}</div>
              {s.subtitle && <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{s.subtitle}</div>}
            </div>
            {(s.onClick || s.href) && <ChevronRight className="h-4 w-4 text-slate-400" />}
          </>
        );
        const cls = "flex w-full items-center gap-3 py-3.5 text-left";
        return (
          <li key={i}>
            {s.href ? (
              <Link href={s.href} className={cls}>
                {body}
              </Link>
            ) : s.onClick ? (
              <button type="button" onClick={s.onClick} className={cls}>
                {body}
              </button>
            ) : (
              <div className={cls}>{body}</div>
            )}
          </li>
        );
      })}
    </ol>
  );
}

/** Vertical timeline ("Rental record", "Sublet status"): ticks for done, a navy dot for now. */
export function Timeline({
  items,
}: {
  items: { title: React.ReactNode; date?: React.ReactNode; state: StepState; badge?: React.ReactNode }[];
}) {
  return (
    <ol className="relative">
      {items.map((it, i) => (
        <li key={i} className="relative flex gap-3 pb-4 last:pb-0">
          {i < items.length - 1 && (
            <span className={cn("absolute left-[9px] top-6 bottom-0 w-0.5", it.state === "done" ? "bg-emerald-200 dark:bg-emerald-500/30" : "bg-slate-200 dark:bg-white/10")} />
          )}
          {it.state === "done" ? (
            <CheckDot className="mt-0.5" />
          ) : it.state === "current" ? (
            <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border-2 border-primary-700 bg-white dark:bg-slate-900">
              <span className="h-2 w-2 rounded-full bg-primary-700" />
            </span>
          ) : (
            <span className="mt-0.5 h-5 w-5 shrink-0 rounded-full border-2 border-slate-300 bg-white dark:border-white/20 dark:bg-slate-900" />
          )}
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className={cn("text-sm font-semibold", it.state === "todo" ? "text-slate-500" : "text-slate-800 dark:text-white")}>{it.title}</span>
              {it.badge}
            </div>
            {it.date && <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{it.date}</div>}
          </div>
        </li>
      ))}
    </ol>
  );
}

// ----------------------------------------------------------------- tabs, misc

/** Underlined segmented tabs ("Timeline · Documents · Payments", "Overview · Listings · Applications"). */
export function SegmentTabs<T extends string>({ tabs, value, onChange }: { tabs: { key: T; label: string }[]; value: T; onChange: (key: T) => void }) {
  return (
    <div role="tablist" className="flex gap-1 rounded-xl bg-slate-100 p-1 dark:bg-white/10">
      {tabs.map((t) => (
        <button
          key={t.key}
          role="tab"
          type="button"
          aria-selected={value === t.key}
          onClick={() => onChange(t.key)}
          className={cn(
            "flex-1 rounded-lg px-2 py-1.5 text-xs font-semibold transition-colors",
            value === t.key ? "bg-white text-primary-700 shadow-sm dark:bg-slate-800 dark:text-white" : "text-slate-500 dark:text-slate-400",
          )}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

/** Rounded filter pills ("All · Tenants · Landlords · Support", "Filters · Price · Room type"); they wrap, never scroll sideways. */
export function PillTabs<T extends string>({ tabs, value, onChange }: { tabs: { key: T; label: string }[]; value: T; onChange: (key: T) => void }) {
  return (
    <div className="flex flex-wrap gap-2 pb-1">
      {tabs.map((t) => (
        <button
          key={t.key}
          type="button"
          onClick={() => onChange(t.key)}
          aria-pressed={value === t.key}
          className={cn(
            "shrink-0 rounded-full border px-3.5 py-1.5 text-xs font-semibold transition-colors",
            value === t.key
              ? "border-primary-700 bg-primary-700 text-white"
              : "border-slate-200 bg-white text-slate-600 dark:border-white/15 dark:bg-transparent dark:text-slate-300",
          )}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

/** Label/value rows ("Key details"). */
export function KeyValues({ rows }: { rows: { label: string; value: React.ReactNode }[] }) {
  return (
    <dl className="divide-y divide-slate-100 text-sm dark:divide-white/10">
      {rows.map((r) => (
        <div key={r.label} className="flex justify-between gap-4 py-2">
          <dt className="text-slate-500 dark:text-slate-400">{r.label}</dt>
          <dd className="text-right font-medium text-slate-800 dark:text-slate-100">{r.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Big number tile on dashboards ("3 Active listings"). */
export function StatTile({ value, label, href, icon }: { value: React.ReactNode; label: string; href?: string; icon?: React.ReactNode }) {
  const body = (
    <>
      {icon ? <div className="text-primary-700 dark:text-white">{icon}</div> : <div className="text-2xl font-extrabold text-primary-700 dark:text-white">{value}</div>}
      <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">{label}</div>
    </>
  );
  return (
    <AppCard href={href} className="p-3.5">
      {body}
    </AppCard>
  );
}

/** Soft notice box ("Under review", "Zoiko Rooms does not process your rent"). */
export function Notice({ children, tone = "info", icon, title }: { children: React.ReactNode; tone?: "info" | "warning" | "success"; icon?: React.ReactNode; title?: React.ReactNode }) {
  return (
    <div
      className={cn(
        "flex gap-3 rounded-xl border p-3 text-xs leading-relaxed",
        tone === "info" && "border-slate-200 bg-slate-50 text-slate-600 dark:border-white/10 dark:bg-white/5 dark:text-slate-300",
        tone === "warning" && "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200",
        tone === "success" && "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200",
      )}
    >
      {icon && <span className="mt-0.5 shrink-0 [&_svg]:h-4 [&_svg]:w-4">{icon}</span>}
      <div>
        {title && <div className="mb-0.5 font-semibold">{title}</div>}
        {children}
      </div>
    </div>
  );
}

export function AppEmpty({ icon, title, text, action, tight }: { icon?: React.ReactNode; title: string; text?: string; action?: React.ReactNode; tight?: boolean }) {
  return (
    <div className={`flex flex-col items-center px-6 text-center ${tight ? "py-5" : "py-12"}`}>
      {icon && <IconTile size="lg">{icon}</IconTile>}
      <div className="mt-3 text-[15px] font-bold text-primary-700 dark:text-white">{title}</div>
      {text && <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{text}</p>}
      {action && <div className="mt-4 w-full max-w-xs">{action}</div>}
    </div>
  );
}

export function AppLoading({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
      <Loader2 className="h-5 w-5 animate-spin" />
      {label}
    </div>
  );
}

export function AppError({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="py-10 text-center">
      <p className="text-sm text-slate-600 dark:text-slate-300">{message}</p>
      {onRetry && (
        <AppButton tone="outline" full={false} onClick={onRetry} className="mt-3 h-10">
          Try again
        </AppButton>
      )}
    </div>
  );
}

/** Money as the design shows it: "£950". */
export function formatMoney(amount: number | null | undefined, currency = "GBP") {
  if (amount == null || Number.isNaN(amount)) return "—";
  try {
    return new Intl.NumberFormat("en-GB", { style: "currency", currency, maximumFractionDigits: amount % 1 === 0 ? 0 : 2 }).format(amount);
  } catch {
    return `${currency} ${amount}`;
  }
}
