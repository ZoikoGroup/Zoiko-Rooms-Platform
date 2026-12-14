import type { ComponentType } from "react";
import type { CaseStatus } from "@/components/user/UserHelpSupportManager";

export interface SupportCaseRowItem {
  id: string;
  /** The title. */
  t: string;
  /** What the case is about (the linked record). */
  link: string;
  st: CaseStatus;
  /** "3 h ago" */
  upd: string;
}

export interface SupportCaseRowStatus {
  label: string;
  badgeCls: string;
  icon: ComponentType<{ className?: string }>;
}

/**
 * One support case in a list (BUG-007). The first line of each side -- the title on the left, the status pill and the action
 * button on the right -- is a row of the SAME height with its contents centred, so the title, the pill and the button line up
 * on one line. "Updated 3 h ago" sits on the second line under the pill, level with the case's description on the left.
 * Before, the pill and "Updated ..." were stacked in a column and the button was centred against the whole column, so it sat
 * lower than the pill.
 */
export function SupportCaseRow({
  item,
  status,
  variant = "home",
  onOpen,
}: {
  item: SupportCaseRowItem;
  status: SupportCaseRowStatus;
  variant?: "home" | "list";
  onOpen: (id: string) => void;
}) {
  const StatusIcon = status.icon;
  const isAction = item.st === "action";
  const spacing = variant === "home" ? "py-3.5" : "py-4";
  const highlight = isAction
    ? variant === "home"
      ? "bg-red-50/30 -mx-3 px-3 rounded-xl dark:bg-red-950/10"
      : "bg-red-50/40 -mx-2 px-2 rounded-xl dark:bg-red-950/10"
    : "";
  return (
    <li className={`flex flex-col gap-2 ${spacing} sm:flex-row sm:items-start sm:justify-between sm:gap-4 ${highlight}`}>
      <div className="min-w-0">
        <div className="flex min-h-[30px] items-center gap-2" data-testid="case-first-line-left">
          <span className="font-mono text-xs font-bold text-slate-500">#{item.id}</span>
          <span className="text-sm font-bold text-slate-900 dark:text-white">{item.t}</span>
        </div>
        <p className="text-xs leading-4 text-slate-500 dark:text-slate-400">{item.link}</p>
      </div>

      <div className="flex w-full flex-col gap-0.5 sm:w-auto sm:items-end">
        <div className="flex min-h-[30px] items-center justify-between gap-3 sm:justify-end" data-testid="case-first-line-right">
          <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${status.badgeCls}`}>
            <StatusIcon className="h-3 w-3" />
            {status.label}
          </span>
          <button
            type="button"
            onClick={() => onOpen(item.id)}
            className={`rounded-xl px-3 py-1.5 text-xs font-bold leading-4 transition shadow-2xs ${
              isAction
                ? "bg-red-600 text-white hover:bg-red-700"
                : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
            }`}
          >
            {isAction ? "Respond" : item.st === "resolved" || item.st === "closed" ? "View Resolution" : "View Case"}
          </button>
        </div>
        <span className="text-[11px] leading-4 text-slate-400 sm:text-right">Updated {item.upd}</span>
      </div>
    </li>
  );
}
