"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { API_BASE_URL } from "@/lib/api-client";
import { fileNameFor, isApiFileLink } from "@/lib/app/file-links";

type Status = { kind: "busy" | "error"; text: string } | null;

/**
 * Android app only: taps on links to the person's own files on the API (agreement PDF,
 * decision records...) fetch the file with their sign-in and pass it to the app, which
 * opens Android's share sheet. See lib/app/file-links.ts.
 */
export function AppFileLinks() {
  const [status, setStatus] = useState<Status>(null);

  useEffect(() => {
    let hideTimer = 0;
    const show = (s: Status, ms = 0) => {
      window.clearTimeout(hideTimer);
      setStatus(s);
      if (ms) hideTimer = window.setTimeout(() => setStatus(null), ms);
    };

    async function openFile(href: string, downloadAttr: string | null) {
      show({ kind: "busy", text: "Opening…" });
      try {
        const res = await fetch(href, { credentials: "include" });
        if (!res.ok) {
          const body = await res.json().catch(() => ({}));
          const detail = typeof body?.detail === "string" ? body.detail : typeof body?.detail?.message === "string" ? body.detail.message : "";
          show({ kind: "error", text: detail || (res.status === 404 ? "This file isn't available." : "Could not open this file.") }, 5000);
          return;
        }
        const blob = await res.blob();
        const name = fileNameFor(href, blob.type || res.headers.get("content-type") || "", res.headers.get("content-disposition"), downloadAttr);
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = name;
        a.click(); // the app's page script sends blob: downloads to the share sheet
        window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
        show(null);
      } catch {
        show({ kind: "error", text: "Can't reach Zoiko Rooms. Check your connection and try again." }, 5000);
      }
    }

    const onClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0) return;
      const a = (e.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!a || !isApiFileLink(a.href, API_BASE_URL)) return;
      e.preventDefault();
      e.stopPropagation();
      void openFile(a.href, a.getAttribute("download"));
    };
    document.addEventListener("click", onClick, true);
    return () => {
      document.removeEventListener("click", onClick, true);
      window.clearTimeout(hideTimer);
    };
  }, []);

  if (!status) return null;
  return (
    <div
      role={status.kind === "error" ? "alert" : "status"}
      className="fixed inset-x-4 top-4 z-[70] mx-auto flex max-w-sm items-center gap-2 rounded-xl bg-slate-900 px-4 py-3 text-sm font-medium text-white shadow-xl dark:bg-slate-800"
    >
      {status.kind === "busy" && <Loader2 className="h-4 w-4 shrink-0 animate-spin" />}
      <span>{status.text}</span>
    </div>
  );
}
