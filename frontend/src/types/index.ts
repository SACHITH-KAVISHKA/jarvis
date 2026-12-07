export type Role = "user" | "assistant" | "system" | "tool";

export interface Message {
  id: number;
  conversation_id: number;
  role: Role;
  content: string;
  created_at: string;
}

export interface Conversation {
  id: number;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Health {
  status: string;
  backend: string;
  database: string;
  ai_provider: string;
  telegram: string;
  version: string;
  timestamp: string;
}

export interface Settings {
  appearance: { theme: "dark" | "light" | "system" };
  ai: { provider: string; model: string; response_style: "concise" | "balanced" | "detailed" };
  conversation: {
    enter_to_send: boolean;
    show_timestamps: boolean;
    speak_replies: boolean;
    wake_word: boolean;
  };
  privacy: { save_history: boolean; memory_enabled: boolean };
  system: { backend: string; database: string; ai: string; app_version: string };
}

export type SettingsUpdate = Partial<Omit<Settings, "system">>;

/** A message being streamed; `pending` marks the in-flight assistant reply. */
export interface ChatMessage extends Omit<Message, "id" | "created_at"> {
  id: number | string;
  created_at?: string;
  pending?: boolean;
  error?: boolean;
}

export type ActionStatus = "done" | "failed" | "needs_confirmation" | "denied";

/** A real action JARVIS took on the PC (stored as a `tool` message). */
export interface ActionInfo {
  tool: string;
  status: ActionStatus;
  summary: string;
}

/** SSE event shapes emitted by POST /api/chat/stream. */
export type StreamEvent =
  | { type: "meta"; conversation_id: number; user_message_id: number }
  | { type: "title"; title: string }
  | { type: "chunk"; text: string }
  | { type: "action"; tool: string; status: ActionStatus; summary: string }
  | { type: "done"; message_id: number }
  | { type: "error"; message: string };
