"use client";

import { useEffect } from "react";

/**
 * App view has no sideways scrolling anywhere (globals.css, html[data-appview]). Tables
 * from the website's full pages are shown as stacked cards there: one card per row, one
 * labelled line per column. This labels each cell with its column heading
 * (data-label), so the cards keep the headings; it re-runs as pages change.
 */
export function AppNoSideScroll() {
  useEffect(() => {
    const label = () => {
      document.querySelectorAll<HTMLTableElement>("table").forEach((table) => {
        const heads = Array.from(table.querySelectorAll("thead th")).map((th) => (th.textContent || "").trim());
        table.classList.add("zr-stacked");
        table.querySelectorAll("tbody tr").forEach((tr) => {
          Array.from(tr.children).forEach((cell, i) => {
            const text = heads[i] ?? "";
            if (cell.getAttribute("data-label") !== text) cell.setAttribute("data-label", text);
          });
        });
      });
    };
    label();
    let queued = false;
    const observer = new MutationObserver(() => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => {
        queued = false;
        label();
      });
    });
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);
  return null;
}
