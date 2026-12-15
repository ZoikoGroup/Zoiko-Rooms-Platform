"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Clock,
  Ellipsis,
  History,
  Languages,
  Loader2,
  Mail,
  Maximize2,
  Mic,
  Minimize2,
  Send,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import {
  UserChatConversation,
  UserChatMessage,
  createUserChatConversation,
  deleteUserChatConversation,
  listUserChatMessages,
  listUserChatConversations,
  streamUserChatMessage,
  translateUserChatTexts,
} from "@/lib/user-chat";
import { MarkdownMessage } from "@/components/admin/chat/MarkdownMessage";
import { AssistantAvatar } from "@/components/chat/AssistantAvatar";
import { ExternalDiscoveryCard } from "@/components/user/chat/ExternalDiscoveryCard";
import { AssistantHome } from "@/components/user/chat/AssistantHome";
import { stripCitationMarkers } from "@/lib/chat-text";
import { AssistantStatus } from "@/components/user/chat/AssistantStatus";
import { ChatHeaderMenu } from "@/components/user/chat/ChatHeaderMenu";
import { ChatLanguageMenu } from "@/components/user/chat/ChatLanguageMenu";
import {
  TRANSLATE_FAILED_NOTE,
  TRANSLATING_NOTE,
  useChatLanguage,
  type ChatLanguage,
} from "@/components/user/chat/chat-language";
import { suggestFollowUps } from "@/components/user/chat/follow-ups";
import {
  DEFAULT_LEAD_SUMMARY,
  ExternalCard,
  ExternalSearchResponse,
  LEAD_SUMMARY_FIELDS,
  requestProviderContact,
  searchRooms,
} from "@/lib/external-search";
import { sendContactEmail } from "@/lib/contact-email";
import { cn } from "@/lib/utils";
import { useSpeechRecognition } from "@/hooks/useSpeechRecognition";
import { useAppView } from "@/lib/app-view";
import { useSpeechSynthesis } from "@/hooks/useSpeechSynthesis";
import { classifyRisk, type RiskClass } from "@/lib/risk";

interface UserChatPanelProps {
  open: boolean;
  onClose: () => void;
  onUnread?: () => void;
}

// Smaller on phones so the four header buttons never crowd the title.
const HEADER_BUTTON =
  "flex h-8 w-8 shrink-0 sm:h-10 sm:w-10 items-center justify-center rounded-xl border border-slate-200 text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-700 dark:border-white/10 dark:text-slate-400 dark:hover:bg-white/10 dark:hover:text-slate-200";

const EXPANDED_KEY = "zoiko-user-chat-expanded";

function readExpanded(): boolean {
  try {
    return window.localStorage.getItem(EXPANDED_KEY) === "1";
  } catch {
    return false;
  }
}

function relativeTime(iso: string): string {
  const seconds = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;
  return new Date(iso).toLocaleDateString();
}

function TypingDots() {
  return (
    <span className="flex items-center gap-1 py-1">
      <span className="typing-dot-1 h-1.5 w-1.5 rounded-full bg-slate-400 dark:bg-slate-500" />
      <span className="typing-dot-2 h-1.5 w-1.5 rounded-full bg-slate-400 dark:bg-slate-500" />
      <span className="typing-dot-3 h-1.5 w-1.5 rounded-full bg-slate-400 dark:bg-slate-500" />
    </span>
  );
}

/** Optional values for the consented lead-summary fields (Section 7.4). */
const LEAD_DETAIL_INPUTS = [
  { key: "move_in_window", label: "Move-in date", placeholder: "e.g. from 1 November" },
  { key: "budget_band", label: "Monthly budget", placeholder: "e.g. 800-1000" },
  { key: "occupants", label: "Number of occupants", placeholder: "e.g. 1" },
  { key: "requirements", label: "Requirements", placeholder: "e.g. furnished, near a station" },
];

export function UserChatPanel({ open, onClose }: UserChatPanelProps) {
  const [conversations, setConversations] = useState<UserChatConversation[]>([]);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [activeTitle, setActiveTitle] = useState<string>("");
  const [isContinuing, setIsContinuing] = useState(false);

  const [messages, setMessages] = useState<UserChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [streamingText, setStreamingText] = useState("");
  const [toolActivity, setToolActivity] = useState<string | null>(null);
  const [toolErrors, setToolErrors] = useState<string[]>([]);
  const [sending, setSending] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [lastFailedContent, setLastFailedContent] = useState<string | null>(null);

  const [pendingRisk, setPendingRisk] = useState<RiskClass>("R0");
  const [serverRisk, setServerRisk] = useState<RiskClass | null>(null);
  const [serverActionTier, setServerActionTier] = useState<string | null>(null);
  const [serverDetermination, setServerDetermination] = useState(false);
  const [handoffSuggested, setHandoffSuggested] = useState(false);

  const [historyOpen, setHistoryOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const [languageOpen, setLanguageOpen] = useState(false);
  const languageButtonRef = useRef<HTMLButtonElement | null>(null);
  const { language, setLanguage, t } = useChatLanguage();
  // Earlier messages follow the chat language: each message keeps its original text and
  // a translation per language, filled in when the language is switched.
  const [translations, setTranslations] = useState<Record<number, Partial<Record<ChatLanguage, string>>>>({});
  const translationsRef = useRef(translations);
  const inflightRef = useRef(new Set<string>());
  const failedRef = useRef(new Set<string>());
  const [translating, setTranslating] = useState(false);
  const [translateFailed, setTranslateFailed] = useState(false);
  const closeMenu = useCallback(() => setMenuOpen(false), []);
  // Remembered per browser; this panel only renders client-side once opened.
  const [expanded, setExpanded] = useState(() => typeof window !== "undefined" && readExpanded());
  const toggleExpanded = () => {
    setExpanded((value) => {
      try {
        window.localStorage.setItem(EXPANDED_KEY, value ? "0" : "1");
      } catch {
        // Storage unavailable (private mode, blocked): the toggle still works for this visit.
      }
      return !value;
    });
  };
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [connectedToast, setConnectedToast] = useState(false);

  const [contactOpen, setContactOpen] = useState(false);
  const [contactSubject, setContactSubject] = useState("");
  const [contactMessage, setContactMessage] = useState("");
  const [contactSending, setContactSending] = useState(false);
  const [contactSent, setContactSent] = useState(false);
  const [contactError, setContactError] = useState<string | null>(null);

  const [extOpen, setExtOpen] = useState(false);
  const [extCity, setExtCity] = useState("");
  const [extBudget, setExtBudget] = useState("");
  const [extLoading, setExtLoading] = useState(false);
  const [extError, setExtError] = useState<string | null>(null);
  const [extResult, setExtResult] = useState<ExternalSearchResponse | null>(null);
  const [contactCard, setContactCard] = useState<ExternalCard | null>(null);
  const [contactNote, setContactNote] = useState("");
  const [contactLeadDetails, setContactLeadDetails] = useState<Record<string, string>>({});
  const [contactConsent, setContactConsent] = useState<string[]>([]);
  const [contactPending, setContactPending] = useState(false);
  const [contactConfirmed, setContactConfirmed] = useState(false);
  const [contactSubmitError, setContactSubmitError] = useState<string | null>(null);

  const scrollRef = useRef<HTMLDivElement>(null);
  const stickToBottomRef = useRef(true);
  const abortRef = useRef<AbortController | null>(null);
  const streamBufRef = useRef("");
  const toastShownRef = useRef(false);

  const speech = useSpeechRecognition();
  // Phone / app: a short placeholder that fits on one line (no cut-off text or scrollbar).
  const { appView } = useAppView();
  const synthesis = useSpeechSynthesis();

  const scrollToBottom = useCallback((smooth = true) => {
    scrollRef.current?.scrollTo({
      top: scrollRef.current.scrollHeight,
      behavior: smooth ? "smooth" : "auto",
    });
  }, []);

  useEffect(() => {
    if (!open) {
      abortRef.current?.abort();
      return;
    }
    let cancelled = false;
    stickToBottomRef.current = true;
    (async () => {
      try {
        const list = await listUserChatConversations();
        if (cancelled) return;
        setConversations(list);
      } catch {
        if (!cancelled) setError("Couldn't reach the assistant. Is the backend running?");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open]);

  useEffect(() => {
    translationsRef.current = translations;
  }, [translations]);

  /** Text of a message in the chat's current language (original until translated). */
  const shown = (message: UserChatMessage) => translations[message.id]?.[language] ?? message.content;

  /** Remember the language a new message was written in, so switching back shows it unchanged. */
  const seedTranslation = (message: UserChatMessage, source?: { lang: ChatLanguage; display?: string }) =>
    setTranslations((prev) => {
      const known: Partial<Record<ChatLanguage, string>> = { ...prev[message.id], [source?.lang ?? language]: message.content };
      if (source?.display && source.display !== message.content) known[language] = source.display;
      return { ...prev, [message.id]: known };
    });

  function addMessage(message: UserChatMessage, source?: { lang: ChatLanguage; display?: string }) {
    setMessages((prev) => [...prev, message]);
    seedTranslation(message, source);
  }

  // Translate whatever is not yet available in the current language.
  useEffect(() => {
    if (!open) return;
    const pending = messages.filter((m) => {
      const key = `${m.id}:${language}`;
      return !translationsRef.current[m.id]?.[language] && !inflightRef.current.has(key) && !failedRef.current.has(key);
    });
    if (pending.length === 0) return;
    pending.forEach((m) => inflightRef.current.add(`${m.id}:${language}`));
    setTranslating(true);
    setTranslateFailed(false);
    let alive = true;
    (async () => {
      for (let i = 0; i < pending.length; i += 40) {
        const batch = pending.slice(i, i + 40);
        try {
          const result = await translateUserChatTexts(batch.map((m) => m.content), language);
          setTranslations((prev) => {
            const next = { ...prev };
            batch.forEach((m, index) => {
              next[m.id] = { ...next[m.id], [language]: result[index] };
            });
            return next;
          });
        } catch {
          batch.forEach((m) => failedRef.current.add(`${m.id}:${language}`));
          setTranslateFailed(true);
        } finally {
          batch.forEach((m) => inflightRef.current.delete(`${m.id}:${language}`));
        }
      }
      // Clear whenever nothing is left in flight, even if a newer run of this effect took over.
      if (inflightRef.current.size === 0) setTranslating(false);
    })();
    return () => {
      alive = false;
    };
  }, [messages, language, open]);

  useEffect(() => {
    if (stickToBottomRef.current) scrollToBottom(!sending);
  }, [messages, streamingText, toolActivity, sending, scrollToBottom]);

  function handleScroll() {
    const el = scrollRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    stickToBottomRef.current = distanceFromBottom < 80;
  }

  function toggleMic() {
    if (speech.isListening) {
      speech.stopListening();
    } else {
      speech.clearError();
      speech.startListening((transcript) => {
        setInput(transcript);
      });
    }
  }

  function startNewChat() {
    abortRef.current?.abort();
    synthesis.stop();
    speech.stopListening();
    setActiveId(null);
    setActiveTitle("");
    setIsContinuing(false);
    setMessages([]);
    setStreamingText("");
    setToolActivity(null);
    setToolErrors([]);
    setError(null);
    setLastFailedContent(null);
    setHistoryOpen(false);
  }

  async function handleContactSend() {
    if (!contactSubject.trim() || !contactMessage.trim()) return;
    setContactSending(true);
    setContactError(null);
    try {
      await sendContactEmail(contactSubject.trim(), contactMessage.trim());
      setContactSent(true);
      setContactSubject("");
      setContactMessage("");
    } catch {
      setContactError("Failed to send. Please try again.");
    } finally {
      setContactSending(false);
    }
  }

  async function runExternalSearch() {
    const city = extCity.trim();
    if (!city || extLoading) return;
    setExtLoading(true);
    setExtError(null);
    setExtResult(null);
    setContactCard(null);
    const budget = Number(extBudget);
    try {
      const result = await searchRooms({
        city,
        maxPrice: Number.isFinite(budget) && budget > 0 ? budget : undefined,
      });
      setExtResult(result);
    } catch (err) {
      setExtError((err as Error).message);
    } finally {
      setExtLoading(false);
    }
  }

  function openContactConsent(card: ExternalCard) {
    if (!card.opportunityId) return;
    setContactCard(card);
    setContactNote("");
    setContactLeadDetails({});
    setContactConsent(DEFAULT_LEAD_SUMMARY);
    setContactConfirmed(false);
    setContactSubmitError(null);
  }

  function toggleConsent(field: string) {
    setContactConsent((prev) =>
      prev.includes(field) ? prev.filter((f) => f !== field) : [...prev, field]
    );
  }

  async function submitContactRequest() {
    if (!contactCard?.opportunityId || contactPending) return;
    setContactPending(true);
    setContactSubmitError(null);
    try {
      await requestProviderContact(contactCard.opportunityId, {
        message: contactNote.trim() || "Please connect me with the provider.",
        consentFields: contactConsent,
        leadDetails: Object.fromEntries(
          Object.entries(contactLeadDetails).filter(([k, v]) => contactConsent.includes(k) && v.trim())
        ),
      });
      setContactConfirmed(true);
    } catch (err) {
      setContactSubmitError((err as Error).message);
    } finally {
      setContactPending(false);
    }
  }

  function closeExternalSearch() {
    setExtOpen(false);
    setContactCard(null);
  }

  async function selectConversation(id: number) {
    abortRef.current?.abort();
    synthesis.stop();
    speech.stopListening();
    try {
      const history = await listUserChatMessages(id);
      setActiveId(id);
      setActiveTitle(conversations.find((c) => c.id === id)?.title ?? "");
      setIsContinuing(true);
      setMessages(history);
      // Past chats are shown as stored; they are translated only when the language is switched.
      setTranslations((prev) => {
        const next = { ...prev };
        history.forEach((m) => {
          next[m.id] = { ...next[m.id], [language]: next[m.id]?.[language] ?? m.content };
        });
        return next;
      });
        setStreamingText("");
      setToolActivity(null);
      setToolErrors([]);
      setError(null);
      setLastFailedContent(null);
      setHistoryOpen(false);
      stickToBottomRef.current = true;
    } catch {
      setError("Couldn't load that conversation.");
    }
  }

  async function handleDeleteConfirmed(id: number) {
    try {
      await deleteUserChatConversation(id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (id === activeId) startNewChat();
    } catch {
      setError("Couldn't delete that conversation.");
    } finally {
      setConfirmDeleteId(null);
    }
  }

  /** `source` is for text not written in the chat language (quick questions are English). */
  async function sendMessage(contentOverride?: string, source?: { lang: ChatLanguage; display?: string }) {
    const content = (contentOverride ?? input).trim();
    if (!content || sending) return;

    speech.stopListening();
    abortRef.current?.abort();
    setInput("");
    setError(null);
    setLastFailedContent(null);
    setSending(true);
    setStreamingText("");
    setToolActivity(null);
    setToolErrors([]);
    setPendingRisk(classifyRisk(content));
    streamBufRef.current = "";

    addMessage({ id: Date.now(), role: "user", content, createdAt: new Date().toISOString() }, source);

    try {
      let conversationId = activeId;
      if (!conversationId) {
        const created = await createUserChatConversation();
        conversationId = created.id;
        setActiveId(conversationId);
        setActiveTitle(content.slice(0, 60));
        setConversations((prev) => [{ ...created, title: content.slice(0, 60) }, ...prev]);
      }

      const controller = new AbortController();
      abortRef.current = controller;

      let assistantDone = "";
      for await (const event of streamUserChatMessage(conversationId, content, controller.signal, language)) {
        if (event.type === "text") {
          streamBufRef.current += event.text;
          setStreamingText(streamBufRef.current);
        } else if (event.type === "tool") {
          setToolActivity(event.name);
        } else if (event.type === "tool_error") {
          setToolErrors((prev) => [...prev, event.name]);
        } else if (event.type === "done") {
          assistantDone = event.content;
          const g = event.guardrail;
          if (g) {
            // Trust the server-computed classification over any client guess.
            setServerRisk((g.risk as RiskClass) ?? null);
            setServerActionTier(g.action_tier ?? null);
            setServerDetermination(Boolean(g.determination_blocked));
            if (g.risk) setPendingRisk(g.risk as RiskClass);
          }
          setHandoffSuggested(Boolean(event.handoffSuggested));
        } else if (event.type === "error") {
          throw new Error(event.message);
        }
      }

      const finalContent = assistantDone || streamBufRef.current;
      if (!finalContent.trim()) {
        // The assistant returned nothing: say so and offer a retry instead of failing silently.
        setError(t("The assistant didn't return an answer. Please try again."));
        setLastFailedContent(content);
      }
      if (finalContent.trim()) {
        addMessage({
          id: Date.now() + 1,
          role: "assistant",
          content: finalContent,
          createdAt: new Date().toISOString(),
        });
      }
      if (
        process.env.NODE_ENV === "development" &&
        !toastShownRef.current &&
        assistantDone
      ) {
        toastShownRef.current = true;
        setConnectedToast(true);
        setTimeout(() => setConnectedToast(false), 3500);
      }
    } catch (err) {
      if ((err as Error).name === "AbortError") {
        const partial = streamBufRef.current;
        if (partial.trim()) {
          setMessages((prev) => [
            ...prev,
            {
              id: Date.now() + 1,
              role: "assistant",
              content: `${partial}\n\n_(stopped)_`,
              createdAt: new Date().toISOString(),
            },
          ]);
        }
      } else {
        setError((err as Error).message);
        setLastFailedContent(content);
      }
    } finally {
      setStreamingText("");
      setToolActivity(null);
      setSending(false);
      abortRef.current = null;
    }
  }

  if (!open) return null;

  const waitingForFirstToken = sending && !streamingText && !toolActivity;

  return (
    <>
      {/* Click-away backdrop */}
      <button
        aria-label="Close chat"
        onClick={onClose}
        className="fixed inset-0 z-40 bg-black/20 backdrop-blur-[2px]"
      />

      <aside
        aria-label="Ask Zoiko AI assistant"
        className={cn(
          "animate-chat-panel-open fixed inset-x-0 bottom-0 z-50 flex h-[100dvh] w-full flex-col overflow-hidden border border-slate-200/60 bg-white shadow-2xl shadow-primary-900/20 dark:border-white/10 dark:bg-slate-900",
          "sm:inset-x-auto sm:bottom-24 sm:right-6 sm:w-[calc(100vw-3rem)] sm:rounded-2xl",
          expanded ? "sm:h-[88vh] sm:max-w-[960px]" : "sm:h-[88vh] sm:max-w-[560px]"
        )}
        data-expanded={expanded ? "true" : "false"}
      >
        <header className="relative border-b border-slate-100 dark:border-white/10">
          <div className="flex items-center justify-between gap-2 px-3 py-2.5 sm:px-4 sm:py-3">
            <div className="flex min-w-0 flex-1 items-center gap-2 sm:gap-3">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src="/zoikorooms-icon-png.png" alt="" className="h-10 w-10 shrink-0 rounded-xl sm:h-12 sm:w-12 sm:rounded-2xl" draggable={false} />
              <div className="min-w-0 overflow-hidden">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src="/logo.webp"
                  alt="Zoiko Rooms"
                  className="h-5 w-auto max-w-[130px] object-contain object-left sm:h-6 sm:max-w-[180px] dark:box-content dark:rounded-md dark:bg-white dark:px-1.5 dark:py-0.5"
                  draggable={false}
                />
                <p className="hidden truncate text-xs text-slate-500 dark:text-slate-400 sm:block">
                  {isContinuing && activeTitle ? activeTitle : t("Your rental & hosting helper")}
                </p>
                <AssistantStatus />
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-1 sm:gap-1.5">
              <button
                onClick={() => setHistoryOpen(true)}
                aria-label="Conversation history"
                title="History"
                className={HEADER_BUTTON}
              >
                <History className="h-4 w-4 sm:h-5 sm:w-5" />
              </button>
              <button
                onClick={toggleExpanded}
                aria-label={expanded ? "Exit full view" : "Expand"}
                title={expanded ? "Exit full view" : "Expand"}
                className={cn(HEADER_BUTTON, "hidden sm:flex")}
              >
                {expanded ? <Minimize2 className="h-[18px] w-[18px]" /> : <Maximize2 className="h-[18px] w-[18px]" />}
              </button>
              <button
                ref={languageButtonRef}
                onClick={() => {
                  setMenuOpen(false);
                  setLanguageOpen((value) => !value);
                }}
                aria-label={t("Language")}
                aria-haspopup="menu"
                aria-expanded={languageOpen}
                title={t("Language")}
                className={HEADER_BUTTON}
              >
                <Languages className="h-4 w-4 sm:h-5 sm:w-5" />
              </button>
              <button
                ref={menuButtonRef}
                onClick={() => {
                  setLanguageOpen(false);
                  setMenuOpen((value) => !value);
                }}
                aria-label="More options"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                title="More options"
                className={HEADER_BUTTON}
              >
                <Ellipsis className="h-4 w-4 sm:h-5 sm:w-5" />
              </button>
              <button onClick={onClose} aria-label="Close chat" title="Close" className={cn(HEADER_BUTTON, "bg-slate-100 dark:bg-white/10")}>
                <X className="h-4 w-4 sm:h-5 sm:w-5" />
              </button>
            </div>
          </div>
          <ChatLanguageMenu
            open={languageOpen}
            language={language}
            label={t("Language")}
            onSelect={setLanguage}
            onClose={() => setLanguageOpen(false)}
            triggerRef={languageButtonRef}
          />
          <ChatHeaderMenu
            t={t}
            open={menuOpen}
            onClose={closeMenu}
            onNewChat={startNewChat}
            onContact={() => { setContactOpen(true); setContactSent(false); setContactError(null); }}
            triggerRef={menuButtonRef}
          />
        </header>

        {isContinuing && (
          <div className="flex items-center gap-1.5 border-b border-slate-100 bg-slate-50 px-5 py-1.5 text-[11px] font-medium text-slate-500 dark:border-white/10 dark:bg-white/5 dark:text-slate-400">
            <Clock className="h-3 w-3" />
            Continuing: {activeTitle || "previous conversation"}
          </div>
        )}

        <div ref={scrollRef} onScroll={handleScroll} className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {messages.length === 0 && !streamingText && (
            <div className="flex flex-col gap-3">
              <AssistantHome onAsk={(text) => sendMessage(text, { lang: "EN", display: t(text) })} disabled={sending} t={t} />
              <p className="text-center text-[11px] leading-relaxed text-slate-400 dark:text-slate-500">
                {t(
                  "Ask Zoiko is an AI assistant. It can provide information and help you use Zoiko Rooms. It does not make eligibility, compliance, ranking, application, payment, agreement, or tenancy decisions."
                )}
              </p>
            </div>
          )}

          {messages.map((message) => (
            <div key={message.id} className="contents">
            {message.role === "user" ? (
              <div className="flex justify-end">
                <div className="animate-chat-msg-right max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-tr-sm bg-primary-700 px-4 py-2.5 text-sm leading-relaxed text-white">
                  {shown(message)}
                </div>
              </div>
            ) : (
              <div className="animate-chat-msg-left flex flex-col">
                <div className="flex items-start gap-2.5">
                  <AssistantAvatar />
                  <div className="max-w-[85%] rounded-2xl rounded-tl-sm bg-white px-4 py-2.5 text-sm leading-relaxed text-slate-700 ring-1 ring-slate-200 dark:bg-white/5 dark:text-slate-200 dark:ring-white/10">
                    <MarkdownMessage content={shown(message)} />
                  </div>
                </div>
                {synthesis.isSupported && (
                  <div className="ml-9 mt-1 flex">
                    <button
                      onClick={() => synthesis.speak(String(message.id), stripCitationMarkers(shown(message)))}
                      aria-label={synthesis.speakingId === String(message.id) ? "Stop reading" : "Read aloud"}
                      title={synthesis.speakingId === String(message.id) ? "Stop reading" : "Read aloud"}
                      className={cn(
                        "flex h-6 w-6 items-center justify-center rounded-full transition-colors",
                        synthesis.speakingId === String(message.id)
                          ? "bg-primary-100 text-primary-700 dark:bg-primary-500/20 dark:text-primary-300"
                          : "text-slate-300 hover:bg-slate-100 hover:text-slate-500 dark:text-slate-600 dark:hover:bg-white/10 dark:hover:text-slate-300"
                      )}
                    >
                      {synthesis.speakingId === String(message.id) ? (
                        <VolumeX className="h-3.5 w-3.5" />
                      ) : (
                        <Volume2 className="h-3.5 w-3.5" />
                      )}
                    </button>
                  </div>
                )}
              </div>
            )}
            </div>
          ))}

          {(translating || translateFailed) && messages.length > 0 && (
            <p
              role="status"
              className="my-1 rounded-full bg-slate-50 px-3 py-1.5 text-center text-[11px] text-slate-500 dark:bg-white/5 dark:text-slate-400"
            >
              {translateFailed ? t(TRANSLATE_FAILED_NOTE) : t(TRANSLATING_NOTE)}
            </p>
          )}

          {!sending && messages.length > 0 && messages[messages.length - 1].role === "assistant" && (
            <div className="animate-chat-fade-slide ml-9 flex flex-wrap gap-1.5">
              {suggestFollowUps(
                [...messages].reverse().find((m) => m.role === "user")?.content ?? "",
                messages.filter((m) => m.role === "user").map((m) => m.content)
              ).map((question) => (
                <button
                  key={question}
                  type="button"
                  onClick={() => sendMessage(t(question))}
                  className="rounded-full px-3 py-1.5 text-xs font-medium text-slate-600 ring-1 ring-slate-200 transition-colors hover:bg-slate-100 hover:text-slate-800 dark:text-slate-300 dark:ring-white/10 dark:hover:bg-white/10"
                >
                  {t(question)}
                </button>
              ))}
            </div>
          )}

          {(streamingText || waitingForFirstToken || toolActivity || toolErrors.length > 0) && (
            <div className="animate-chat-msg-left flex flex-col gap-2">
              {(serverRisk === "R3" || serverRisk === "R4" || serverRisk === "R2" || pendingRisk === "R2") && (
                <div className="max-w-[85%] rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs leading-relaxed text-amber-700 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-300">
                  For confirmed status on this topic, use the record shown in Zoiko Rooms or contact the
                  appropriate support route. Ask Zoiko can explain status but does not determine or change it.
                </div>
              )}
              {(serverActionTier === "A3" || serverDetermination) && (
                <div className="max-w-[85%] rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs leading-relaxed text-red-700 dark:border-red-500/30 dark:bg-red-500/10 dark:text-red-300">
                  This topic requires human confirmation. A Zoiko rooms team member should confirm the
                  authoritative status before you act on it.
                </div>
              )}
              {handoffSuggested && (
                <div className="max-w-[85%] rounded-xl border border-sky-200 bg-sky-50 px-3.5 py-2.5 text-xs leading-relaxed text-sky-700 dark:border-sky-500/30 dark:bg-sky-500/10 dark:text-sky-300">
                  You asked for a person — a team member can look into this with you.
                  <button
                    onClick={() => setContactOpen(true)}
                    className="ml-1.5 font-semibold underline underline-offset-2"
                  >
                    Contact a human
                  </button>
                </div>
              )}
              <div className="flex items-start gap-2.5">
                <AssistantAvatar />
              <div className="max-w-[85%] rounded-2xl rounded-tl-sm bg-white px-4 py-2.5 text-sm leading-relaxed text-slate-700 ring-1 ring-slate-200 dark:bg-white/5 dark:text-slate-200 dark:ring-white/10">
                {streamingText && <MarkdownMessage content={streamingText} />}
                {streamingText && <span className="chat-reveal-caret" aria-hidden="true" />}
                {waitingForFirstToken && <TypingDots />}
                {toolActivity && (
                  <span className="mt-1 flex items-center gap-1.5 text-xs text-slate-400">
                    <Loader2 className="h-3 w-3 animate-spin" /> Looking up {toolActivity}…
                  </span>
                )}
                {toolErrors.map((name, i) => (
                  <p key={`${name}-${i}`} className="mt-1 flex items-start gap-1.5 text-xs text-amber-600 dark:text-amber-400">
                    <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                    Couldn&apos;t fetch that data ({name}). Please try rephrasing or try again.
                  </p>
                ))}
              </div>
            </div>
          </div>
          )}

          {error && (
            <div className="flex items-start gap-2 rounded-2xl bg-accent-50 px-4 py-3 text-sm text-accent-700 dark:bg-accent-500/10 dark:text-accent-300">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span className="flex-1">{error}</span>
              {lastFailedContent && !sending && (
                <button
                  onClick={() => sendMessage(lastFailedContent)}
                  className="shrink-0 rounded-full px-3 py-1 text-xs font-semibold underline-offset-2 hover:underline"
                >
                  {t("Retry")}
                </button>
              )}
            </div>
          )}
          <div className="h-px" />
        </div>

        <footer className="border-t border-slate-100 p-4 dark:border-white/10">
          {speech.error && (
            <div className="mb-2 flex items-center gap-2 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-700 dark:bg-amber-500/10 dark:text-amber-300">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              <span className="flex-1">{speech.error}</span>
              <button onClick={speech.clearError} className="shrink-0 text-amber-500 hover:text-amber-700">
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              sendMessage();
            }}
            className="flex items-end gap-1.5 rounded-[1.75rem] border border-slate-200 bg-slate-50 py-1.5 pl-2 pr-1.5 transition-shadow focus-within:ring-1 focus-within:ring-primary-600 dark:border-white/10 dark:bg-white/5"
          >
            <span
              aria-hidden="true"
              className="mb-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-accent-50 text-accent-600 dark:bg-accent-500/15 dark:text-accent-300"
            >
              <Sparkles className="h-[18px] w-[18px]" />
            </span>
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  sendMessage();
                }
              }}
              rows={1}
              aria-label="Message Ask Zoiko"
              placeholder={t(speech.isListening ? "Listening…" : appView ? "Ask Zoiko anything…" : "Ask me anything about rooms, listings, payments, or rules…")}
              disabled={sending}
              className="max-h-32 min-w-0 flex-1 resize-none bg-transparent px-1 py-2.5 text-sm text-slate-700 outline-none placeholder:text-slate-400 disabled:opacity-60 dark:text-slate-200"
            />
            {speech.isSupported && (
              <button
                type="button"
                onClick={toggleMic}
                disabled={sending}
                aria-label={speech.isListening ? "Stop listening" : "Start voice input"}
                title={speech.isListening ? "Stop listening" : "Voice input"}
                className={cn(
                  "mb-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full transition-colors disabled:opacity-50",
                  speech.isListening
                    ? "bg-accent-600 text-white animate-pulse"
                    : "text-slate-500 hover:bg-slate-200 hover:text-slate-700 dark:text-slate-400 dark:hover:bg-white/15 dark:hover:text-slate-200"
                )}
              >
                <Mic className="h-[18px] w-[18px]" />
              </button>
            )}
            {sending ? (
              <button
                type="button"
                onClick={() => abortRef.current?.abort()}
                aria-label="Stop generating"
                title="Stop generating"
                className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-slate-300 text-slate-700 transition-colors hover:bg-slate-400 dark:bg-white/20 dark:text-slate-100"
              >
                <Square className="h-4 w-4 fill-current" />
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                aria-label="Send message"
                className="flex h-11 w-14 shrink-0 items-center justify-center rounded-full bg-accent-600 text-white transition-colors hover:bg-accent-700 disabled:opacity-50"
              >
                <Send className="h-5 w-5" />
              </button>
            )}
          </form>
          <p className="mt-2.5 text-center text-[10px] leading-relaxed text-slate-400 dark:text-slate-500">
            {t("Provides information and helps you use Zoiko Rooms. It does not make platform decisions.")}
            <br />
            {t("Zoiko Rooms is a trading name of Zoiko Realty Group.")}
          </p>
        </footer>

        {contactOpen && (
          <div className="animate-fade-up absolute inset-0 z-20 flex flex-col rounded-2xl bg-white dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4 dark:border-white/10">
              <p className="text-sm font-bold text-slate-800 dark:text-slate-100">Contact Admin</p>
              <button
                onClick={() => setContactOpen(false)}
                aria-label="Close"
                className="flex h-9 w-9 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-white/10 dark:hover:text-slate-200"
              >
                <X className="h-[18px] w-[18px]" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-5">
              {contactSent ? (
                <div className="flex flex-col items-center justify-center gap-3 py-12 text-center">
                  <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-emerald-100 text-emerald-600 dark:bg-emerald-500/20 dark:text-emerald-400">
                    <Mail className="h-6 w-6" />
                  </span>
                  <p className="text-sm font-medium text-slate-700 dark:text-slate-200">Message sent to admin</p>
                  <p className="text-xs text-slate-400">We&apos;ll get back to you as soon as possible.</p>
                  <button
                    onClick={() => { setContactSent(false); setContactOpen(false); }}
                    className="mt-2 rounded-xl bg-primary-700 px-4 py-2 text-xs font-semibold text-white hover:bg-primary-800"
                  >
                    Done
                  </button>
                </div>
              ) : (
                <div className="flex flex-col gap-4">
                  <p className="text-xs leading-relaxed text-slate-400">
                    Couldn&apos;t find what you needed? Send a message directly to our admin team.
                  </p>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400">Subject</label>
                    <input
                      type="text"
                      value={contactSubject}
                      onChange={(e) => setContactSubject(e.target.value)}
                      placeholder="What do you need help with?"
                      maxLength={255}
                      className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none placeholder:text-slate-400 focus:border-primary-400 focus:ring-1 focus:ring-primary-400 dark:border-white/10 dark:bg-white/5 dark:text-slate-200"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400">Message</label>
                    <textarea
                      value={contactMessage}
                      onChange={(e) => setContactMessage(e.target.value)}
                      placeholder="Describe your question or issue in detail..."
                      rows={5}
                      className="w-full resize-none rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none placeholder:text-slate-400 focus:border-primary-400 focus:ring-1 focus:ring-primary-400 dark:border-white/10 dark:bg-white/5 dark:text-slate-200"
                    />
                  </div>
                  {contactError && (
                    <p className="flex items-center gap-1.5 text-xs text-accent-600 dark:text-accent-400">
                      <AlertTriangle className="h-3.5 w-3.5" /> {contactError}
                    </p>
                  )}
                  <button
                    onClick={handleContactSend}
                    disabled={contactSending || !contactSubject.trim() || !contactMessage.trim()}
                    className="self-end rounded-xl bg-primary-700 px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-primary-800 disabled:opacity-50"
                  >
                    {contactSending ? "Sending..." : "Send to Admin"}
                  </button>
                </div>
              )}
            </div>
          </div>
        )}

        {historyOpen && (
          <div className="animate-fade-up absolute inset-0 z-20 flex flex-col rounded-2xl bg-white dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4 dark:border-white/10">
              <p className="text-sm font-bold text-slate-800 dark:text-slate-100">{t("Conversations")}</p>
              <button
                onClick={() => setHistoryOpen(false)}
                aria-label="Close history"
                className="flex h-9 w-9 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-white/10 dark:hover:text-slate-200"
              >
                <X className="h-[18px] w-[18px]" />
              </button>
            </div>
            <div className="flex-1 space-y-1 overflow-y-auto p-3">
              {conversations.length === 0 && (
                <p className="px-3 py-8 text-center text-sm text-slate-400">{t("No past conversations yet.")}</p>
              )}
              {conversations.map((conversation) =>
                confirmDeleteId === conversation.id ? (
                  <div
                    key={conversation.id}
                    className="flex items-center justify-between gap-2 rounded-xl bg-accent-50 px-3 py-2.5 text-xs dark:bg-accent-500/10"
                  >
                    <span className="font-medium text-accent-700 dark:text-accent-300">Delete this chat?</span>
                    <span className="flex gap-1.5">
                      <button
                        onClick={() => handleDeleteConfirmed(conversation.id)}
                        className="rounded-lg bg-accent-600 px-2.5 py-1 font-semibold text-white hover:bg-accent-700"
                      >
                        Delete
                      </button>
                      <button
                        onClick={() => setConfirmDeleteId(null)}
                        className="rounded-lg px-2.5 py-1 font-medium text-slate-500 hover:bg-black/5 dark:hover:bg-white/10"
                      >
                        Cancel
                      </button>
                    </span>
                  </div>
                ) : (
                  <div
                    key={conversation.id}
                    className={cn(
                      "group flex items-center gap-2 rounded-xl px-3 py-2.5 transition-colors",
                      conversation.id === activeId
                        ? "bg-primary-50 dark:bg-primary-500/10"
                        : "hover:bg-slate-100 dark:hover:bg-white/10"
                    )}
                  >
                    <button onClick={() => selectConversation(conversation.id)} className="min-w-0 flex-1 text-left">
                      <p className="truncate text-sm font-medium text-slate-700 dark:text-slate-200">
                        {conversation.title}
                      </p>
                      <p className="text-xs text-slate-400">{relativeTime(conversation.updatedAt)}</p>
                    </button>
                    <button
                      onClick={() => setConfirmDeleteId(conversation.id)}
                      aria-label={`Delete ${conversation.title}`}
                      className="shrink-0 rounded-lg p-1.5 text-slate-300 transition-colors hover:bg-accent-50 hover:text-accent-600 group-hover:visible dark:text-slate-600 dark:hover:bg-accent-500/10"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                )
              )}
            </div>
          </div>
        )}

        {extOpen && (
          <div className="animate-fade-up absolute inset-0 z-20 flex flex-col rounded-2xl bg-white dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4 dark:border-white/10">
              <p className="text-sm font-bold text-slate-800 dark:text-slate-100">Find rooms</p>
              <button
                onClick={closeExternalSearch}
                aria-label="Close search"
                className="flex h-9 w-9 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-white/10 dark:hover:text-slate-200"
              >
                <X className="h-[18px] w-[18px]" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5">
              {contactCard ? (
                <div className="flex flex-col gap-4">
                  <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs leading-relaxed text-amber-700 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-300">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>
                      External providers are not verified by Zoiko Rooms. Zoiko Rooms will coordinate with the
                      provider on your behalf; a direct introduction happens only after the provider accepts and
                      Zoiko Rooms completes its checks.
                    </span>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400">
                      What may Zoiko Rooms share with the provider?
                    </label>
                    <p className="mb-1 px-2 text-xs text-slate-500 dark:text-slate-400">
                      Only a short summary of what you&apos;re looking for, so the provider can say whether the room
                      fits.
                    </p>
                    {LEAD_SUMMARY_FIELDS.map(({ key, label }) => (
                      <label
                        key={key}
                        className="flex cursor-pointer items-center gap-2 rounded-xl px-2 py-2 text-sm text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-white/5"
                      >
                        <input
                          type="checkbox"
                          checked={contactConsent.includes(key)}
                          onChange={() => toggleConsent(key)}
                          className="h-4 w-4 rounded accent-primary-700"
                        />
                        <span>{label}</span>
                      </label>
                    ))}
                    <p className="mt-2 px-2 text-xs text-slate-500 dark:text-slate-400">
                      Not shared until the provider accepts the introduction: your name, phone, email, ID documents,
                      home address and payment details.
                    </p>
                  </div>
                  {LEAD_DETAIL_INPUTS.filter(({ key }) => contactConsent.includes(key)).map(({ key, label, placeholder }) => (
                    <div key={key}>
                      <label htmlFor={`lead-${key}`} className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400">
                        {label} (optional)
                      </label>
                      <input
                        id={`lead-${key}`}
                        value={contactLeadDetails[key] ?? ""}
                        onChange={(e) => setContactLeadDetails((prev) => ({ ...prev, [key]: e.target.value }))}
                        maxLength={120}
                        placeholder={placeholder}
                        className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-700 outline-none placeholder:text-slate-400 focus:border-primary-400 focus:ring-1 focus:ring-primary-400 dark:border-white/10 dark:bg-white/5 dark:text-slate-200"
                      />
                    </div>
                  ))}
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400">
                      Note to the provider (optional)
                    </label>
                    <textarea
                      value={contactNote}
                      onChange={(e) => setContactNote(e.target.value)}
                      rows={3}
                      placeholder="e.g. I'm looking for a room from mid-October."
                      className="w-full resize-none rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none placeholder:text-slate-400 focus:border-primary-400 focus:ring-1 focus:ring-primary-400 dark:border-white/10 dark:bg-white/5 dark:text-slate-200"
                    />
                  </div>
                  {contactSubmitError && (
                    <p className="flex items-center gap-1.5 text-xs text-accent-600 dark:text-accent-400">
                      <AlertTriangle className="h-3.5 w-3.5" /> {contactSubmitError}
                    </p>
                  )}
                  <button
                    onClick={submitContactRequest}
                    disabled={contactPending || contactConsent.length === 0}
                    className="self-end rounded-xl bg-primary-700 px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-primary-800 disabled:opacity-50"
                  >
                    {contactPending ? "Requesting..." : "Confirm request"}
                  </button>
                  {contactConfirmed && (
                    <div className="flex items-center gap-2 rounded-xl bg-emerald-50 px-3.5 py-3 text-xs font-medium text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300">
                      <Check className="h-4 w-4 shrink-0" />
                      Request recorded. Zoiko Rooms will contact the provider and update you here when they respond.
                    </div>
                  )}
                </div>
              ) : (
                <div className="flex flex-col gap-3.5">
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400">
                      Area / city
                    </label>
                    <input
                      type="text"
                      value={extCity}
                      onChange={(e) => setExtCity(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter") runExternalSearch(); }}
                      placeholder="e.g. Bristol"
                      className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none placeholder:text-slate-400 focus:border-primary-400 focus:ring-1 focus:ring-primary-400 dark:border-white/10 dark:bg-white/5 dark:text-slate-200"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400">
                      Max budget per month (optional)
                    </label>
                    <input
                      type="number"
                      min={0}
                      value={extBudget}
                      onChange={(e) => setExtBudget(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter") runExternalSearch(); }}
                      placeholder="e.g. 900"
                      className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700 outline-none placeholder:text-slate-400 focus:border-primary-400 focus:ring-1 focus:ring-primary-400 dark:border-white/10 dark:bg-white/5 dark:text-slate-200"
                    />
                  </div>
                  <button
                    onClick={runExternalSearch}
                    disabled={!extCity.trim() || extLoading}
                    className="w-full rounded-xl bg-primary-700 px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-primary-800 disabled:opacity-50"
                  >
                    {extLoading ? "Searching..." : "Search"}
                  </button>

                  {extError && (
                    <p className="flex items-center gap-1.5 rounded-xl bg-accent-50 px-3.5 py-2.5 text-xs text-accent-700 dark:bg-accent-500/10 dark:text-accent-300">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0" /> {extError}
                    </p>
                  )}

                  {extResult && (
                    <div className="flex flex-col gap-3">
                      {extResult.state === "INTERNAL_VERIFIED" && (
                        <>
                          <div className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs leading-relaxed text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300">
                            <Check className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                            <span>{extResult.disclosureText}</span>
                          </div>
                          <div className="flex flex-col gap-2">
                            {extResult.internalResults.map((room) => (
                              <div
                                key={room.id}
                                className="rounded-2xl bg-white px-3.5 py-2.5 text-sm ring-1 ring-slate-200 dark:bg-white/5 dark:ring-white/10"
                              >
                                <div className="flex items-start justify-between gap-2">
                                  <p className="font-semibold text-slate-800 dark:text-slate-100">{room.name}</p>
                                  <span
                                    className={
                                      room.verificationStatus === "INTERNAL_VERIFIED"
                                        ? "shrink-0 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300"
                                        : "shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-white/10 dark:text-slate-300"
                                    }
                                  >
                                    {room.verificationStatus === "INTERNAL_VERIFIED"
                                      ? "Property & authority verified"
                                      : "Verification incomplete"}
                                  </span>
                                </div>
                                <p className="text-xs text-slate-500 dark:text-slate-400">
                                  {room.city} · {room.roomType ?? "private room"}
                                </p>
                                <p className="text-xs font-semibold text-primary-700 dark:text-primary-300">
                                  {room.currency ? `${room.currency} ` : ""}
                                  {Number(room.pricePerMonth).toLocaleString()} per month
                                </p>
                              </div>
                            ))}
                          </div>
                        </>
                      )}

                      {extResult.state === "EXTERNAL_DISCOVERED" && (
                        <>
                          <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs leading-relaxed text-amber-700 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-300">
                            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                            <span>{extResult.disclosureText}</span>
                          </div>
                          <div className="flex flex-col gap-2.5">
                            {extResult.externalMatches.map((card, i) => (
                              <ExternalDiscoveryCard
                                key={card.opportunityId ?? `ext-${i}`}
                                card={card}
                                onRequestContact={openContactConsent}
                              />
                            ))}
                          </div>
                        </>
                      )}

                      {(extResult.state === "BLOCKED" || extResult.state === "INTERNAL_ZERO") && (
                        <div className="flex items-start gap-2 rounded-xl bg-slate-100 px-3.5 py-2.5 text-xs leading-relaxed text-slate-600 dark:bg-white/5 dark:text-slate-300">
                          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                          <span>{extResult.disclosureText}</span>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </aside>

      {connectedToast && process.env.NODE_ENV === "development" && (
        <div className="animate-fade-up fixed bottom-6 left-6 z-[70] flex items-center gap-2.5 rounded-2xl bg-white px-4 py-3 shadow-xl shadow-primary-900/20 ring-1 ring-emerald-200 dark:bg-slate-800 dark:ring-emerald-500/30">
          <span className="flex h-6 w-6 items-center justify-center rounded-full bg-emerald-100 text-emerald-600 dark:bg-emerald-500/20 dark:text-emerald-400">
            <svg viewBox="0 0 20 20" fill="currentColor" className="h-3.5 w-3.5">
              <path
                fillRule="evenodd"
                d="M16.7 5.3a1 1 0 010 1.4l-7.5 7.5a1 1 0 01-1.4 0l-3.5-3.5a1 1 0 111.4-1.4l2.8 2.79 6.8-6.8a1 1 0 011.4 0z"
                clipRule="evenodd"
              />
            </svg>
          </span>
          <p className="text-xs font-semibold text-slate-700 dark:text-slate-200">
            Ask Zoiko connected (Zoiko Assist)
          </p>
        </div>
      )}
    </>
  );
}
