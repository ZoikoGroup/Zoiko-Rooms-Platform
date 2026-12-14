import { Check, Circle } from "lucide-react";
import { passwordChecks, passwordStrength, type PasswordContext } from "@/lib/password-policy";

const BAR: Record<string, string> = {
  weak: "bg-red-500",
  fair: "bg-amber-500",
  good: "bg-lime-500",
  strong: "bg-emerald-500",
};
const WORD: Record<string, string> = { weak: "Weak", fair: "Fair", good: "Good", strong: "Strong" };

/** Live guidance under a "new password" field: a strength bar and every rule with a tick once it is met. Shown only once
 *  the person starts typing, so the form does not open with a wall of red. */
export function PasswordChecklist({ password, context, className = "" }: { password: string; context?: PasswordContext; className?: string }) {
  if (!password) return null;
  const checks = passwordChecks(password, context);
  const { level, met, total } = passwordStrength(password, context);
  return (
    <div className={`space-y-2 text-xs ${className}`} aria-live="polite" data-testid="password-checklist">
      <div className="flex items-center gap-2">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700" role="presentation">
          <div className={`h-full rounded-full transition-all ${BAR[level] ?? "bg-slate-300"}`} style={{ width: `${(met / total) * 100}%` }} />
        </div>
        <span className="w-12 text-right font-semibold text-slate-600 dark:text-slate-300">{WORD[level]}</span>
      </div>
      <ul className="grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
        {checks.map((c) => (
          <li key={c.id} className={`flex items-start gap-1.5 ${c.ok ? "text-emerald-700 dark:text-emerald-400" : "text-slate-500 dark:text-slate-400"}`}>
            {c.ok ? <Check className="mt-0.5 h-3 w-3 shrink-0" aria-hidden /> : <Circle className="mt-0.5 h-3 w-3 shrink-0" aria-hidden />}
            <span>
              {c.label}
              <span className="sr-only">{c.ok ? " (done)" : " (not yet)"}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
