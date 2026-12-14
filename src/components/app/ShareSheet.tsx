"use client";

import { useState } from "react";
import { Check, Copy, Mail, MessageCircle } from "lucide-react";
import { BottomSheet } from "@/components/app/discovery/RoomCard";
import { copyText } from "@/lib/app/share";
import { cn } from "@/lib/utils";

/** Shown when no share sheet is available: the link, Copy, WhatsApp and Email. */
export function ShareSheet({ open, title, url, onClose }: { open: boolean; title: string; url: string; onClose: () => void }) {
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);
  const text = `${title}\n${url}`;
  const close = () => {
    setCopied(null);
    onClose();
  };
  return (
    <BottomSheet open={open} title="Share this room" onClose={close}>
      <p className="truncate text-sm font-semibold text-slate-800 dark:text-white">{title}</p>
      <div className="mt-2 flex items-center gap-2">
        <input
          readOnly
          value={url}
          aria-label="Link to this room"
          onFocus={(e) => e.currentTarget.select()}
          className="h-11 min-w-0 flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm text-slate-700 outline-none dark:border-white/15 dark:bg-slate-800 dark:text-slate-200"
        />
        <button
          type="button"
          onClick={async () => setCopied((await copyText(url)) ? "yes" : "no")}
          className={cn(
            "flex h-11 shrink-0 items-center gap-1.5 rounded-xl px-4 text-sm font-semibold text-white transition-colors",
            copied === "yes" ? "bg-emerald-600" : "bg-primary-700 hover:bg-primary-800 dark:bg-primary-500"
          )}
        >
          {copied === "yes" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
          {copied === "yes" ? "Copied" : "Copy"}
        </button>
      </div>
      <p role="status" className="mt-1.5 min-h-4 text-xs text-slate-500 dark:text-slate-400">
        {copied === "yes" ? "Link copied. Paste it anywhere to share." : copied === "no" ? "Press and hold the link to copy it." : ""}
      </p>
      <div className="mt-3 grid grid-cols-2 gap-2 pb-2">
        <a
          href={`https://wa.me/?text=${encodeURIComponent(text)}`}
          target="_blank"
          rel="noopener noreferrer"
          className="flex h-11 items-center justify-center gap-2 rounded-xl border border-slate-200 text-sm font-semibold text-slate-700 hover:bg-slate-50 dark:border-white/15 dark:text-slate-200 dark:hover:bg-white/5"
        >
          <MessageCircle className="h-4 w-4 text-emerald-600" /> WhatsApp
        </a>
        <a
          href={`mailto:?subject=${encodeURIComponent(title)}&body=${encodeURIComponent(text)}`}
          className="flex h-11 items-center justify-center gap-2 rounded-xl border border-slate-200 text-sm font-semibold text-slate-700 hover:bg-slate-50 dark:border-white/15 dark:text-slate-200 dark:hover:bg-white/5"
        >
          <Mail className="h-4 w-4 text-primary-700 dark:text-primary-300" /> Email
        </a>
      </div>
    </BottomSheet>
  );
}
