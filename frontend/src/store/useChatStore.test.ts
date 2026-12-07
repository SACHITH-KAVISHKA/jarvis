import { beforeEach, describe, expect, it, vi } from "vitest";
import type { StreamCallbacks } from "../services/chat";

// Mock the network layer so the store can be tested deterministically.
vi.mock("../services/api", () => ({
  api: {
    listConversations: vi.fn().mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 }),
    getConversation: vi.fn(),
    renameConversation: vi.fn().mockResolvedValue({}),
    deleteConversation: vi.fn().mockResolvedValue(undefined),
  },
}));

vi.mock("../services/chat", () => ({
  streamChat: vi.fn(
    async (
      _body: unknown,
      cb: StreamCallbacks,
    ) => {
      cb.onEvent({ type: "meta", conversation_id: 7, user_message_id: 1 });
      cb.onEvent({ type: "chunk", text: "Hi " });
      cb.onEvent({ type: "chunk", text: "there" });
      cb.onEvent({ type: "done", message_id: 2 });
      cb.onDone?.();
    },
  ),
}));

import { api } from "../services/api";
import { useChatStore } from "./useChatStore";

function reset() {
  useChatStore.setState({
    conversations: [],
    activeId: null,
    messages: [],
    isStreaming: false,
    lastUserMessage: null,
    abort: null,
    search: "",
  });
}

describe("useChatStore", () => {
  beforeEach(() => {
    reset();
    vi.clearAllMocks();
  });

  it("optimistically adds the user message and streams the assistant reply", async () => {
    await useChatStore.getState().sendMessage("Hello");
    const { messages, isStreaming, activeId } = useChatStore.getState();

    expect(isStreaming).toBe(false);
    expect(activeId).toBe(7); // set from the meta event
    expect(messages).toHaveLength(2);
    expect(messages[0].role).toBe("user");
    expect(messages[0].content).toBe("Hello");
    expect(messages[1].role).toBe("assistant");
    expect(messages[1].content).toBe("Hi there");
    expect(messages[1].pending).toBe(false);
  });

  it("ignores empty messages", async () => {
    await useChatStore.getState().sendMessage("   ");
    expect(useChatStore.getState().messages).toHaveLength(0);
  });

  it("startNewConversation clears active state", () => {
    useChatStore.setState({ activeId: 3, messages: [{ id: 1 } as never] });
    useChatStore.getState().startNewConversation();
    expect(useChatStore.getState().activeId).toBeNull();
    expect(useChatStore.getState().messages).toHaveLength(0);
  });

  it("selectConversation loads messages from the API", async () => {
    (api.getConversation as ReturnType<typeof vi.fn>).mockResolvedValue({
      id: 5,
      title: "T",
      created_at: "",
      updated_at: "",
      messages: [
        { id: 1, conversation_id: 5, role: "user", content: "a", created_at: "" },
      ],
    });
    await useChatStore.getState().selectConversation(5);
    expect(useChatStore.getState().activeId).toBe(5);
    expect(useChatStore.getState().messages).toHaveLength(1);
  });

  it("deleteConversation removes it from the list", async () => {
    useChatStore.setState({
      conversations: [
        { id: 1, title: "a", created_at: "", updated_at: "" },
        { id: 2, title: "b", created_at: "", updated_at: "" },
      ],
    });
    await useChatStore.getState().deleteConversation(1);
    const { conversations } = useChatStore.getState();
    expect(conversations).toHaveLength(1);
    expect(conversations[0].id).toBe(2);
  });
});
