/**
 * Central chat state (Zustand).
 *
 * Owns the conversation list, the active conversation's messages, and the
 * streaming lifecycle. The UI immediately shows the user's message and a pending
 * assistant bubble, then appends streamed chunks — never leaving a blank screen.
 */
import { create } from "zustand";
import { api } from "../services/api";
import { streamChat } from "../services/chat";
import type { ChatMessage, Conversation } from "../types";

interface ChatState {
  conversations: Conversation[];
  activeId: number | null;
  messages: ChatMessage[];
  isStreaming: boolean;
  loadingConversation: boolean;
  search: string;
  lastUserMessage: string | null;
  /** True when the latest message was spoken via the microphone. */
  lastViaVoice: boolean;
  abort: AbortController | null;

  loadConversations: (search?: string) => Promise<void>;
  setSearch: (search: string) => void;
  selectConversation: (id: number) => Promise<void>;
  startNewConversation: () => void;
  sendMessage: (text: string, viaVoice?: boolean) => Promise<void>;
  retryLast: () => Promise<void>;
  stopGeneration: () => void;
  renameConversation: (id: number, title: string) => Promise<void>;
  deleteConversation: (id: number) => Promise<void>;
}

export const useChatStore = create<ChatState>((set, get) => ({
  conversations: [],
  activeId: null,
  messages: [],
  isStreaming: false,
  loadingConversation: false,
  search: "",
  lastUserMessage: null,
  lastViaVoice: false,
  abort: null,

  async loadConversations(search) {
    const page = await api.listConversations(search ?? get().search);
    set({ conversations: page.items });
  },

  setSearch(search) {
    set({ search });
    void get().loadConversations(search);
  },

  async selectConversation(id) {
    if (get().isStreaming) get().stopGeneration();
    set({ loadingConversation: true, activeId: id, messages: [] });
    try {
      const detail = await api.getConversation(id);
      set({ messages: detail.messages });
    } finally {
      set({ loadingConversation: false });
    }
  },

  startNewConversation() {
    if (get().isStreaming) get().stopGeneration();
    set({ activeId: null, messages: [], lastUserMessage: null });
  },

  async sendMessage(text, viaVoice = false) {
    const trimmed = text.trim();
    if (!trimmed || get().isStreaming) return;

    const tempUser: ChatMessage = {
      id: `u-${Date.now()}`,
      conversation_id: get().activeId ?? -1,
      role: "user",
      content: trimmed,
    };
    const pending: ChatMessage = {
      id: `a-${Date.now()}`,
      conversation_id: get().activeId ?? -1,
      role: "assistant",
      content: "",
      pending: true,
    };
    set({
      messages: [...get().messages, tempUser, pending],
      isStreaming: true,
      lastUserMessage: trimmed,
      lastViaVoice: viaVoice,
    });

    const controller = new AbortController();
    set({ abort: controller });
    let createdConversationId: number | null = null;

    const patchPending = (patch: Partial<ChatMessage>) => {
      set({
        messages: get().messages.map((m) =>
          m.id === pending.id ? { ...m, ...patch } : m,
        ),
      });
    };

    await streamChat(
      {
        conversation_id: get().activeId,
        message: trimmed,
        // Spoken questions get speech-friendly answers from the model.
        channel: viaVoice ? "voice" : "web",
      },
      {
        onEvent: (event) => {
          switch (event.type) {
            case "meta":
              createdConversationId = event.conversation_id;
              if (get().activeId === null) set({ activeId: event.conversation_id });
              break;
            case "title":
              // Update the sidebar title for the (possibly new) conversation.
              set({
                conversations: get().conversations.map((c) =>
                  c.id === createdConversationId ? { ...c, title: event.title } : c,
                ),
              });
              break;
            case "action": {
              // Show the real action just above the reply it belongs to.
              const action: ChatMessage = {
                id: `t-${Date.now()}-${Math.random()}`,
                conversation_id: createdConversationId ?? -1,
                role: "tool",
                content: JSON.stringify({ tool: event.tool, status: event.status, summary: event.summary }),
              };
              const msgs = [...get().messages];
              const idx = msgs.findIndex((m) => m.id === pending.id);
              msgs.splice(idx < 0 ? msgs.length : idx, 0, action);
              set({ messages: msgs });
              break;
            }
            case "chunk":
              patchPending({ content: (getPending(get)?.content ?? "") + event.text });
              break;
            case "done":
              patchPending({ pending: false, id: event.message_id });
              break;
            case "error":
              patchPending({ pending: false, error: true, content: event.message });
              break;
          }
        },
        onError: (message) => patchPending({ pending: false, error: true, content: message }),
        onDone: () => {
          set({ isStreaming: false, abort: null });
          // Refresh the list so a brand-new conversation appears / re-sorts.
          void get().loadConversations();
        },
      },
      controller.signal,
    );
    // Ensure streaming flag clears even if onDone didn't fire.
    if (get().isStreaming) set({ isStreaming: false, abort: null });
  },

  async retryLast() {
    const text = get().lastUserMessage;
    if (!text || get().isStreaming) return;
    // Drop the failed assistant bubble and the prior user echo before retrying.
    const msgs = [...get().messages];
    while (msgs.length && msgs[msgs.length - 1].role !== "user") msgs.pop();
    if (msgs.length) msgs.pop(); // remove the echoed user message too
    set({ messages: msgs });
    await get().sendMessage(text, get().lastViaVoice);
  },

  stopGeneration() {
    get().abort?.abort();
    set({
      isStreaming: false,
      abort: null,
      messages: get().messages.map((m) =>
        m.pending ? { ...m, pending: false, content: m.content || "(stopped)" } : m,
      ),
    });
  },

  async renameConversation(id, title) {
    await api.renameConversation(id, title);
    set({
      conversations: get().conversations.map((c) =>
        c.id === id ? { ...c, title } : c,
      ),
    });
  },

  async deleteConversation(id) {
    await api.deleteConversation(id);
    const remaining = get().conversations.filter((c) => c.id !== id);
    set({ conversations: remaining });
    if (get().activeId === id) get().startNewConversation();
  },
}));

// Helper so chunk handler always reads the freshest pending content.
function getPending(get: () => ChatState): ChatMessage | undefined {
  return get().messages.find((m) => m.pending);
}
