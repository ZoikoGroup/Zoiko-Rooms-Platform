import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const api = vi.hoisted(() => ({
  listUserChatConversations: vi.fn(),
  createUserChatConversation: vi.fn(),
  listUserChatMessages: vi.fn(),
  deleteUserChatConversation: vi.fn(),
  streamUserChatMessage: vi.fn(),
}));
vi.mock("@/lib/user-chat", () => api);
vi.mock("@/hooks/useSpeechSynthesis", () => ({
  useSpeechSynthesis: () => ({ isSupported: false, speakingId: null, speak: vi.fn(), stop: vi.fn() }),
}));
vi.mock("@/hooks/useSpeechRecognition", () => ({
  useSpeechRecognition: () => ({
    isSupported: false, isListening: false, error: null,
    startListening: vi.fn(), stopListening: vi.fn(), clearError: vi.fn(),
  }),
}));

import { UserChatPanel } from "@/components/user/chat/UserChatPanel";
import { POPULAR_QUESTIONS } from "@/components/user/chat/assistant-home-content";
import { suggestFollowUps } from "@/components/user/chat/follow-ups";
import { CHAT_LANGUAGES, translateChat, type ChatLanguage } from "@/components/user/chat/chat-language";

const OTHER = ["DE", "FR", "ES", "PT"] as const;
const LABEL = Object.fromEntries(CHAT_LANGUAGES.map((l) => [l.code, l.label])) as Record<ChatLanguage, string>;

/* ---------- BUG-016: every quick question has a translation ---------- */

describe("BUG-016: quick questions are translated in every language", () => {
  const prompts = [
    "payments", "verification", "list a room", "find a room", "hello", "",
    "How do hosts get paid?", "passport", "apply", "landlord",
  ];
  const followUps = [...new Set(prompts.flatMap((p) => suggestFollowUps(p, [], 20)))];
  const homeQuestions = POPULAR_QUESTIONS.map((q) => q.question);

  for (const lang of OTHER) {
    it(`${lang}: all follow-ups and all ${homeQuestions.length} home questions are translated`, () => {
      const missing = [...followUps, ...homeQuestions].filter((q) => translateChat(lang, q) === q);
      expect(missing).toEqual([]);
    });
  }

  it("English passes text through unchanged", () => {
    for (const q of [...followUps, ...homeQuestions]) expect(translateChat("EN", q)).toBe(q);
  });
});

/* ---------- panel behaviour ---------- */

function reply(text: string) {
  return async function* () {
    yield { type: "text", text };
    yield { type: "done", messageId: 1, content: text };
  };
}

function mount() {
  return render(<UserChatPanel open onClose={() => {}} />);
}

async function pickLanguage(code: ChatLanguage) {
  fireEvent.click(screen.getByRole("button", { name: /^(Language|Sprache|Langue|Idioma)$/ }));
  fireEvent.click(await screen.findByRole("menuitemradio", { name: new RegExp(LABEL[code]) }));
}

async function ask(text: string) {
  fireEvent.change(screen.getByLabelText("Message Ask Zoiko"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(screen.getAllByText("Hosts are paid after move-in.").length).toBeGreaterThan(0));
}

describe("UserChatPanel: language and new chats", () => {
  let n = 0;
  beforeEach(() => {
    localStorage.clear();
    n = 0;
    Element.prototype.scrollTo = vi.fn() as never;
    Object.values(api).forEach((f) => f.mockReset());
    api.listUserChatConversations.mockResolvedValue([]);
    api.createUserChatConversation.mockImplementation(async () => ({ id: ++n, title: "New", createdAt: "", updatedAt: "" }));
    api.streamUserChatMessage.mockImplementation(reply("Hosts are paid after move-in."));
  });

  it("BUG-012: opening, and pressing New conversation, creates no conversation", async () => {
    mount();
    await waitFor(() => expect(api.listUserChatConversations).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "More options" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /New conversation/ }));
    expect(api.createUserChatConversation).not.toHaveBeenCalled();
  });

  it("BUG-012: remounting the panel (close/reopen) creates no conversation", async () => {
    for (let i = 0; i < 3; i++) {
      const { unmount } = mount();
      await waitFor(() => expect(api.listUserChatConversations).toHaveBeenCalledTimes(i + 1));
      unmount();
    }
    expect(api.createUserChatConversation).not.toHaveBeenCalled();
  });

  it("BUG-012: two messages in one chat create exactly one conversation", async () => {
    mount();
    await ask("How do hosts get paid?");
    await waitFor(() => expect((screen.getByLabelText("Message Ask Zoiko") as HTMLTextAreaElement).disabled).toBe(false));
    await ask("And fees?");
    expect(api.createUserChatConversation).toHaveBeenCalledTimes(1);
    expect(api.streamUserChatMessage.mock.calls.map((c) => c[0])).toEqual([1, 1]);
  });

  it("BUG-015: no note when switching language on an empty chat", async () => {
    mount();
    await pickLanguage("FR");
    expect(screen.queryByText(/Langue modifiée/)).toBeNull();
  });

  for (const lang of OTHER) {
    it(`BUG-015: mid-chat switch to ${lang} adds a ${lang} note and keeps old messages`, async () => {
      mount();
      await ask("How do hosts get paid?");
      await pickLanguage(lang);
      const note = translateChat(lang, "Language changed. Earlier messages stay in the language they were written in; new replies follow the language you chose.");
      expect(screen.getByText(`${LABEL[lang]} — ${note}`)).toBeInTheDocument();
      expect(screen.getByText("How do hosts get paid?")).toBeInTheDocument();
      expect(screen.getByText("Hosts are paid after move-in.")).toBeInTheDocument();
    });
  }

  it("BUG-015: the note sits right after the last message, and later replies follow it", async () => {
    mount();
    await ask("How do hosts get paid?");
    await pickLanguage("FR");
    api.streamUserChatMessage.mockImplementation(reply("Réponse en français."));
    await waitFor(() => expect((screen.getByLabelText("Message Ask Zoiko") as HTMLTextAreaElement).disabled).toBe(false));
    fireEvent.change(screen.getByLabelText("Message Ask Zoiko"), { target: { value: "Et les frais ?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    await screen.findAllByText("Réponse en français.");
    const note = screen.getByText(/Langue modifiée/);
    const oldReply = screen.getByText("Hosts are paid after move-in.");
    const newUser = screen.getByText("Et les frais ?");
    expect(oldReply.compareDocumentPosition(note) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(note.compareDocumentPosition(newUser) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(api.streamUserChatMessage.mock.calls[1][3]).toBe("FR");
  });

  it("BUG-015: re-selecting the active language adds nothing; notes clear on a new conversation", async () => {
    mount();
    await ask("How do hosts get paid?");
    await pickLanguage("FR");
    await pickLanguage("FR");
    expect(screen.getAllByText(/Langue modifiée/)).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: /Plus d'options|More options/ }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Nouvelle conversation/ }));
    expect(screen.queryByText(/Langue modifiée/)).toBeNull();
  });

  it("BUG-016: home questions follow the language, both ways (greeting 'Hi' flow)", async () => {
    mount();
    await pickLanguage("FR");
    expect(screen.getByRole("button", { name: "Comment fonctionne la vérification ?" })).toBeInTheDocument();
    await pickLanguage("EN");
    expect(screen.getByRole("button", { name: "How does verification work?" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Comment fonctionne la vérification ?" })).toBeNull();
  });

  it("BUG-016: follow-up buttons switch FR -> EN with no French left over", async () => {
    mount();
    await pickLanguage("FR");
    await ask("Hi");
    expect(screen.getByRole("button", { name: "Comment fonctionnent les paiements ?" })).toBeInTheDocument();
    await pickLanguage("EN");
    expect(screen.getByRole("button", { name: "How do payments work?" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Comment fonctionnent les paiements ?" })).toBeNull();
  });

  it("BUG-016: clicking a translated home question sends the English text with the chosen language", async () => {
    mount();
    await pickLanguage("FR");
    fireEvent.click(screen.getByRole("button", { name: "Comment fonctionne la vérification ?" }));
    await waitFor(() => expect(api.streamUserChatMessage).toHaveBeenCalled());
    const [, content, , lang] = api.streamUserChatMessage.mock.calls[0];
    expect(content).toBe("How does verification work?");
    expect(lang).toBe("FR");
  });
});
