"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { MessageSquare, Search, SearchX, X } from "lucide-react";
import { AppEmpty, AppError, AppLoading, AppScreen, IconButton, PillTabs } from "@/components/app/ui";
import { useAppShell } from "@/components/app/AppShellContext";
import { listHostConversations, listRenterConversations, listSupportTickets } from "@/lib/user-api";
import { buildInbox, filterInbox, initials, relativeTime, type InboxFilter, type InboxItem } from "@/lib/app/comms-api";
import { cn } from "@/lib/utils";

const FILTERS: { key: InboxFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "tenants", label: "Tenants" },
  { key: "landlords", label: "Landlords" },
  { key: "support", label: "Support" },
];

const EMPTY_TEXT: Record<InboxFilter, string> = {
  all: "Messages with landlords, tenants and our support team appear here.",
  tenants: "When you host a room, messages from applicants and tenants appear here.",
  landlords: "When you apply for a room, messages with the landlord appear here.",
  support: "Your help requests appear here. Ask us anything from the Zoiko Rooms Support row.",
};

/** Client design screen 18: one inbox for tenants, landlords and support. */
export function MessagesInbox() {
  const { openChat } = useAppShell();
  const [items, setItems] = useState<InboxItem[] | null>(null);
  const [error, setError] = useState(false);
  const [filter, setFilter] = useState<InboxFilter>("all");
  // Design screen 18: the search button opens a box that narrows the list by name or message.
  const [searching, setSearching] = useState(false);
  const [query, setQuery] = useState("");

  const load = useCallback(() => {
    setError(false);
    // A person may only rent or only host: one side failing must not hide the other.
    Promise.allSettled([listRenterConversations(), listHostConversations(), listSupportTickets()]).then(([r, h, t]) => {
      if (r.status === "rejected" && h.status === "rejected" && t.status === "rejected") {
        setError(true);
        setItems((prev) => prev ?? []);
        return;
      }
      setItems(
        buildInbox(r.status === "fulfilled" ? r.value : [], h.status === "fulfilled" ? h.value : [], t.status === "fulfilled" ? t.value : []),
      );
    });
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const q = query.trim().toLowerCase();
  const shown = useMemo(() => {
    const list = items ? filterInbox(items, filter) : [];
    return q ? list.filter((i) => `${i.name} ${i.subtitle}`.toLowerCase().includes(q)) : list;
  }, [items, filter, q]);
  const showSupportRow = (filter === "all" || filter === "support") && (!q || "zoiko rooms support".includes(q));

  function closeSearch() {
    setSearching(false);
    setQuery("");
  }

  return (
    <AppScreen
      title="Messages"
      back
      action={
        <IconButton label={searching ? "Close search" : "Search messages"} onClick={() => (searching ? closeSearch() : setSearching(true))}>
          {searching ? <X /> : <Search />}
        </IconButton>
      }
    >
      {searching && (
        <label className="mb-3 flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-4 py-2.5 dark:border-white/10 dark:bg-white/5">
          <Search className="h-4 w-4 shrink-0 text-slate-400" aria-hidden />
          <input
            autoFocus
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === "Escape" && closeSearch()}
            placeholder="Search by name or message"
            aria-label="Search messages"
            className="min-w-0 flex-1 bg-transparent text-sm text-slate-800 outline-none placeholder:text-slate-400 dark:text-white"
          />
        </label>
      )}
      <PillTabs tabs={FILTERS} value={filter} onChange={setFilter} />
      <div className="mt-3">
        {showSupportRow && (
          <button type="button" onClick={openChat} className="flex w-full items-center gap-3 border-b border-slate-100 py-3 text-left dark:border-white/10">
            <span className="relative h-11 w-11 shrink-0 overflow-hidden rounded-full bg-accent-600">
              <Image src="/zoikorooms-icon-png.png" alt="" fill sizes="44px" className="object-cover" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold text-slate-800 dark:text-white">Zoiko Rooms Support</span>
              <span className="block truncate text-xs text-slate-500 dark:text-slate-400">How can we help?</span>
            </span>
          </button>
        )}
        {items === null ? (
          <AppLoading label="Loading messages…" />
        ) : error ? (
          <AppError message="We couldn't load your messages." onRetry={load} />
        ) : shown.length === 0 && q ? (
          showSupportRow ? null : <AppEmpty icon={<SearchX />} title="No matches" text={`Nothing in your messages matches "${query.trim()}".`} />
        ) : shown.length === 0 ? (
          <AppEmpty icon={<MessageSquare />} title="No messages yet" text={EMPTY_TEXT[filter]} />
        ) : (
          <ul className="divide-y divide-slate-100 dark:divide-white/10">
            {shown.map((item) => (
              <li key={item.key}>
                <InboxRow item={item} />
              </li>
            ))}
          </ul>
        )}
      </div>
    </AppScreen>
  );
}

function InboxRow({ item }: { item: InboxItem }) {
  const when = relativeTime(item.at);
  return (
    <Link href={item.href} className="flex items-center gap-3 py-3">
      <span
        className={cn(
          "flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-sm font-bold",
          item.kind === "support" ? "bg-accent-50 text-accent-600 dark:bg-accent-500/20 dark:text-accent-200" : "bg-primary-50 text-primary-700 dark:bg-primary-500/20 dark:text-primary-100",
        )}
        aria-hidden
      >
        {initials(item.name)}
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline justify-between gap-2">
          <span className={cn("truncate text-sm text-slate-800 dark:text-white", item.unread ? "font-bold" : "font-semibold")}>{item.name}</span>
          {when && <span className="shrink-0 text-[11px] text-slate-400">{when}</span>}
        </span>
        <span className="mt-0.5 flex items-center justify-between gap-2">
          <span className={cn("truncate text-xs", item.unread ? "text-slate-700 dark:text-slate-200" : "text-slate-500 dark:text-slate-400")}>{item.subtitle}</span>
          {item.unread > 0 && (
            <span className="flex h-5 min-w-5 shrink-0 items-center justify-center rounded-full bg-accent-600 px-1.5 text-[11px] font-bold text-white" aria-label={`${item.unread} unread`}>
              {item.unread > 9 ? "9+" : item.unread}
            </span>
          )}
        </span>
      </span>
    </Link>
  );
}
