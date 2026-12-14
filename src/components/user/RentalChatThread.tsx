"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Send } from "lucide-react";
import { RentalMessage } from "@/lib/types";
import { errorMessage } from "@/lib/user-api";
import { cn, formatDateTime } from "@/lib/utils";

/** One in-app message thread (host <-> renter, or renter <-> subtenant).
 *  Loading the thread marks the other side's messages read; new replies show
 *  up without reloading the page.
 *  variant="app": the phone app's chat screen -- the conversation fills the
 *  height and scrolls, the newest message is in view, the typing bar is at the
 *  bottom, and it has dark colours. The website keeps the boxed layout. */
export function RentalChatThread({
  load,
  send,
  placeholder,
  emptyText,
  variant = "web",
}: {
  load: () => Promise<RentalMessage[]>;
  send: (body: string) => Promise<RentalMessage>;
  placeholder: string;
  emptyText: string;
  variant?: "web" | "app";
}) {
  const app = variant === "app";
  const listRef = useRef<HTMLDivElement>(null);
  const [messages, setMessages] = useState<RentalMessage[] | null>(null);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  const refresh = useCallback(() => {
    load()
      .then((items) => {
        setMessages(items);
        setError("");
      })
      .catch((err) => {
        setMessages((prev) => prev ?? []);
        setError(errorMessage(err, "Could not load messages."));
      });
  }, [load]);

  // Switching threads remounts this component (key), so no reset is needed here.
  useEffect(() => {
    refresh();
    const timer = window.setInterval(refresh, 15000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  // Keep the newest message in view when the thread loads or a message arrives.
  const count = messages?.length ?? 0;
  useEffect(() => {
    const el = listRef.current;
    if (el && count) el.scrollTop = el.scrollHeight;
  }, [count]);

  async function handleSend() {
    const text = input.trim();
    if (!text || sending) return;
    setSending(true);
    try {
      const sent = await send(text);
      setMessages((prev) => [...(prev ?? []), sent]);
      setInput("");
      setError("");
    } catch (err) {
      setError(errorMessage(err, "Could not send your message."));
    } finally {
      setSending(false);
    }
  }

  return (
    <div className={app ? "zr-composer flex min-h-0 flex-1 flex-col gap-2" : "space-y-3"}>
      <div
        ref={listRef}
        className={cn(
          "space-y-2 overflow-y-auto",
          app
            ? "-mx-4 min-h-0 flex-1 bg-slate-50 px-4 py-3 dark:bg-slate-900/60"
            : "max-h-[50vh] min-h-32 rounded-2xl border border-[#E1E7F1] bg-[#F7F9FD] p-3"
        )}
      >
        {messages === null ? (
          <p className="text-xs text-[#5B6886] dark:text-slate-400">Loading messages…</p>
        ) : messages.length === 0 ? (
          <p className={cn("text-xs text-[#5B6886] dark:text-slate-400", app && "py-8 text-center text-sm")}>{emptyText}</p>
        ) : (
          messages.map((m) => (
            <div key={m.id} className={`flex ${m.mine ? "justify-end" : "justify-start"}`}>
              <div
                className={cn(
                  "max-w-[88%] sm:max-w-[80%] rounded-2xl px-3 py-2 text-sm",
                  m.mine
                    ? cn("bg-[#0E2F73] text-white", app && "rounded-br-md dark:bg-primary-600")
                    : cn("border border-[#E1E7F1] bg-white text-[#0B1B3F]", app && "rounded-bl-md dark:border-white/10 dark:bg-slate-800 dark:text-slate-100")
                )}
              >
                <p className="whitespace-pre-wrap break-words">{m.body}</p>
                <time className={`mt-1 block text-[10px] ${m.mine ? "text-white/70" : "text-[#5B6886] dark:text-slate-400"}`}>
                  {formatDateTime(m.createdAt)}
                </time>
              </div>
            </div>
          ))
        )}
      </div>
      {error && (
        <p className="text-xs text-[#D80B0B]" role="alert">
          {error}
        </p>
      )}
      <div className="flex items-center gap-2">
        <input
          type="text"
          data-chat-input
          value={input}
          maxLength={2000}
          placeholder={placeholder}
          enterKeyHint="send"
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") handleSend();
          }}
          className={cn(
            "h-11 min-w-0 flex-1 rounded-xl border border-[#E1E7F1] bg-white px-3 text-base sm:text-sm outline-none focus:border-[#0E2F73]",
            app && "rounded-full px-4 dark:border-white/15 dark:bg-slate-900 dark:text-white dark:placeholder:text-slate-500 dark:focus:border-primary-400"
          )}
        />
        <button
          type="button"
          onClick={handleSend}
          disabled={sending || !input.trim()}
          aria-label="Send message"
          className={cn(
            "inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[#0E2F73] text-white transition-colors hover:bg-[#0B2560] disabled:opacity-50",
            app && "rounded-full dark:bg-primary-600"
          )}
        >
          <Send className="h-4 w-4" />
        </button>
      </div>
      <p className={cn("text-xs text-[#5B6886] dark:text-slate-400", app && "text-center text-[11px]")}>
        Keep conversations in Zoiko Rooms — no need to share your phone or email.
      </p>
    </div>
  );
}
