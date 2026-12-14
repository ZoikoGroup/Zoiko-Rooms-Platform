import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const api = vi.hoisted(() => ({
  listUserChatConversations: vi.fn(),
  createUserChatConversation: vi.fn(),
  listUserChatMessages: vi.fn(),
  deleteUserChatConversation: vi.fn(),
  streamUserChatMessage: vi.fn(),
  translateUserChatTexts: vi.fn(),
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
import { CHAT_LANGUAGES, translateChat, TRANSLATING_NOTE, TRANSLATE_FAILED_NOTE, type ChatLanguage } from "@/components/user/chat/chat-language";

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
    // fake translator: tags each text with the target language
    api.translateUserChatTexts.mockImplementation(async (texts: string[], lang: string) =>
      texts.map((x) => `[${lang}] ${x.replace(/^\[[A-Z]{2}\] /, "")}`)
    );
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

  it("BUG-015: switching language on an empty chat translates nothing", async () => {
    mount();
    await pickLanguage("FR");
    expect(api.translateUserChatTexts).not.toHaveBeenCalled();
  });

  for (const lang of OTHER) {
    it(`BUG-015: previous messages are translated to ${lang} when the language changes`, async () => {
      mount();
      await ask("How do hosts get paid?");
      await pickLanguage(lang);
      expect(await screen.findByText(`[${lang}] Hosts are paid after move-in.`)).toBeInTheDocument();
      expect(screen.getByText(`[${lang}] How do hosts get paid?`)).toBeInTheDocument();
      expect(screen.queryByText("Hosts are paid after move-in.")).toBeNull();
      expect(api.translateUserChatTexts).toHaveBeenCalledWith(["How do hosts get paid?", "Hosts are paid after move-in."], lang);
    });
  }

  it("BUG-015: switching back shows the original text without another translation call", async () => {
    mount();
    await ask("How do hosts get paid?");
    await pickLanguage("FR");
    await screen.findByText("[FR] Hosts are paid after move-in.");
    const calls = api.translateUserChatTexts.mock.calls.length;
    await pickLanguage("EN");
    expect(await screen.findByText("Hosts are paid after move-in.")).toBeInTheDocument();
    expect(screen.getByText("How do hosts get paid?")).toBeInTheDocument();
    expect(api.translateUserChatTexts.mock.calls.length).toBe(calls);
    await pickLanguage("FR");
    expect(await screen.findByText("[FR] Hosts are paid after move-in.")).toBeInTheDocument();
    expect(api.translateUserChatTexts.mock.calls.length).toBe(calls);
  });

  it("BUG-015: DE -> FR -> ES keeps translating the whole thread each time", async () => {
    mount();
    await ask("How do hosts get paid?");
    for (const lang of ["DE", "FR", "ES"] as const) {
      await pickLanguage(lang);
      expect(await screen.findByText(`[${lang}] Hosts are paid after move-in.`)).toBeInTheDocument();
      expect(screen.getByText(`[${lang}] How do hosts get paid?`)).toBeInTheDocument();
    }
  });

  it("BUG-015: messages sent after the switch are not re-translated and the request uses the new language", async () => {
    mount();
    await ask("How do hosts get paid?");
    await pickLanguage("FR");
    await screen.findByText("[FR] Hosts are paid after move-in.");
    api.streamUserChatMessage.mockImplementation(reply("Réponse en français."));
    await waitFor(() => expect((screen.getByLabelText("Message Ask Zoiko") as HTMLTextAreaElement).disabled).toBe(false));
    fireEvent.change(screen.getByLabelText("Message Ask Zoiko"), { target: { value: "Et les frais ?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    await screen.findAllByText("Réponse en français.");
    expect(screen.getByText("Et les frais ?")).toBeInTheDocument();
    expect(api.translateUserChatTexts).toHaveBeenCalledTimes(1);
    expect(api.streamUserChatMessage.mock.calls[1][3]).toBe("FR");
    // and going back to English translates the new French messages too
    await pickLanguage("EN");
    expect(await screen.findByText("[EN] Réponse en français.")).toBeInTheDocument();
    expect(screen.getByText("Hosts are paid after move-in.")).toBeInTheDocument();
  });

  it("BUG-015: a quick question clicked in German shows in German in the thread", async () => {
    mount();
    await pickLanguage("DE");
    fireEvent.click(screen.getByRole("button", { name: "Wie funktioniert die Verifizierung?" }));
    await waitFor(() => expect(api.streamUserChatMessage).toHaveBeenCalled());
    expect(api.streamUserChatMessage.mock.calls[0][1]).toBe("How does verification work?");
    expect(await screen.findByText("Wie funktioniert die Verifizierung?")).toBeInTheDocument();
    expect(screen.queryByText("How does verification work?")).toBeNull();
    await pickLanguage("EN");
    expect(await screen.findByText("How does verification work?")).toBeInTheDocument();
  });

  it("BUG-015: a failed translation keeps the original text and says so", async () => {
    mount();
    await ask("How do hosts get paid?");
    api.translateUserChatTexts.mockRejectedValue(new Error("down"));
    await pickLanguage("FR");
    expect(await screen.findByText(translateChat("FR", TRANSLATE_FAILED_NOTE))).toBeInTheDocument();
    expect(screen.getByText("Hosts are paid after move-in.")).toBeInTheDocument();
  });

  it("BUG-015: a translating notice is shown while the request is in flight", async () => {
    mount();
    await ask("How do hosts get paid?");
    let release!: (v: string[]) => void;
    api.translateUserChatTexts.mockReturnValue(new Promise<string[]>((r) => (release = r)));
    await pickLanguage("FR");
    expect(await screen.findByText(translateChat("FR", TRANSLATING_NOTE))).toBeInTheDocument();
    release(["Comment ?", "Réponse."]);
    expect(await screen.findByText("Réponse.")).toBeInTheDocument();
    expect(screen.queryByText(translateChat("FR", TRANSLATING_NOTE))).toBeNull();
  });

  it("BUG-015: opening a past conversation does not trigger a translation call", async () => {
    api.listUserChatConversations.mockResolvedValue([{ id: 9, title: "Old chat", createdAt: "", updatedAt: new Date().toISOString() }]);
    api.listUserChatMessages.mockResolvedValue([
      { id: 1, role: "user", content: "Old question", createdAt: "" },
      { id: 2, role: "assistant", content: "Old answer", createdAt: "" },
    ]);
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Conversation history" }));
    fireEvent.click(await screen.findByText("Old chat"));
    expect(await screen.findByText("Old answer")).toBeInTheDocument();
    expect(api.translateUserChatTexts).not.toHaveBeenCalled();
    await pickLanguage("DE");
    expect(await screen.findByText("[DE] Old answer")).toBeInTheDocument();
    expect(screen.getByText("[DE] Old question")).toBeInTheDocument();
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

describe("UserChatPanel: home screen, empty replies and history titles", () => {
  beforeEach(() => {
    localStorage.clear();
    Element.prototype.scrollTo = vi.fn() as never;
    Object.values(api).forEach((f) => f.mockReset());
    api.listUserChatConversations.mockResolvedValue([]);
    api.createUserChatConversation.mockResolvedValue({ id: 1, title: "New conversation", createdAt: "", updatedAt: new Date().toISOString() });
    api.streamUserChatMessage.mockImplementation(reply("Hosts are paid after move-in."));
    api.translateUserChatTexts.mockImplementation(async (texts: string[]) => texts);
  });

  const HOME: Record<(typeof OTHER)[number], string[]> = {
    DE: ["Hallo! Ich bin Ask Zoiko", "Zimmer finden", "Verifizierung & Sicherheit", "Beliebte Fragen", "Alle anzeigen"],
    FR: ["Bonjour ! Je suis Ask Zoiko", "Trouver une chambre", "Vérification et sécurité", "Questions fréquentes", "Tout voir"],
    ES: ["¡Hola! Soy Ask Zoiko", "Encontrar una habitación", "Verificación y seguridad", "Preguntas populares", "Ver todas"],
    PT: ["Olá! Sou o Ask Zoiko", "Encontrar um quarto", "Verificação e segurança", "Perguntas populares", "Ver tudo"],
  };
  for (const lang of OTHER) {
    it(`BUG-025: the home screen (greeting, categories, labels) is in ${lang}`, async () => {
      mount();
      await pickLanguage(lang);
      for (const text of HOME[lang]) expect(screen.getAllByText((content) => content.includes(text)).length).toBeGreaterThan(0);
      expect(screen.queryByText("Popular questions")).toBeNull();
      expect(screen.queryByText("Account help")).toBeNull();
      expect(screen.getByLabelText("Message Ask Zoiko")).toHaveAttribute("placeholder", translateChat(lang, "Ask me anything about rooms, listings, payments, or rules…"));
    });
  }

  it("BUG-025: back to English restores the English home screen", async () => {
    mount();
    await pickLanguage("ES");
    await pickLanguage("EN");
    expect(screen.getByText("Popular questions")).toBeInTheDocument();
    expect(screen.getByText("Verification & safety")).toBeInTheDocument();
  });

  it("BUG-024: a Verification & safety card whose answer is empty shows an error and Retry", async () => {
    api.streamUserChatMessage.mockImplementation(async function* () {
      yield { type: "done", messageId: 1, content: "" };
    });
    mount();
    fireEvent.click(screen.getByRole("button", { name: /Verification & safety/ }));
    expect(await screen.findByText("The assistant didn't return an answer. Please try again.")).toBeInTheDocument();
    api.streamUserChatMessage.mockImplementation(reply("Verification has three steps."));
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Verification has three steps.")).toBeInTheDocument();
    expect(screen.queryByText("The assistant didn't return an answer. Please try again.")).toBeNull();
  });

  it("BUG-024: the empty-answer message and Retry follow the chat language", async () => {
    api.streamUserChatMessage.mockImplementation(async function* () {
      yield { type: "done", messageId: 1, content: "" };
    });
    mount();
    await pickLanguage("FR");
    fireEvent.click(screen.getByRole("button", { name: /Vérification et sécurité/ }));
    expect(await screen.findByText("L'assistant n'a pas fourni de réponse. Veuillez réessayer.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Réessayer" })).toBeInTheDocument();
  });

  it("BUG-024: the card works the same as typing the question after Hi", async () => {
    mount();
    await ask("Hi");
    await waitFor(() => expect((screen.getByLabelText("Message Ask Zoiko") as HTMLTextAreaElement).disabled).toBe(false));
    await ask("How does ID, property and host verification work?");
    expect(api.streamUserChatMessage).toHaveBeenCalledTimes(2);
  });

  it("BUG-036: History shows the first question as the title, not the placeholder", async () => {
    mount();
    await ask("How do hosts get paid?");
    fireEvent.click(screen.getByRole("button", { name: "Conversation history" }));
    await screen.findByText("Conversations");
    // the History row carries the question as its title (the follow-up chip is the other match)
    expect(screen.getAllByRole("button", { name: /How do hosts get paid\?/ }).length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText("New conversation")).toBeNull();
  });
});

