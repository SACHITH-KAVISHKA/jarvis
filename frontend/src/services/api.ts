/**
 * Thin REST client. All calls go through the Vite dev proxy at `/api`, so no
 * backend URL or secret is ever embedded in the frontend.
 */
import type {
  Conversation,
  ConversationDetail,
  Health,
  Page,
  Settings,
  SettingsUpdate,
} from "../types";

const BASE = "/api";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!resp.ok) {
    let message = `Request failed (${resp.status})`;
    try {
      const body = await resp.json();
      message = body?.error?.message ?? message;
    } catch {
      /* non-JSON error body — keep generic message */
    }
    throw new ApiError(message, resp.status);
  }
  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}

export const api = {
  health: () => request<Health>("/health"),

  listConversations: (search?: string) =>
    request<Page<Conversation>>(
      `/conversations${search ? `?search=${encodeURIComponent(search)}` : ""}`,
    ),

  createConversation: (title?: string) =>
    request<Conversation>("/conversations", {
      method: "POST",
      body: JSON.stringify({ title: title ?? null }),
    }),

  getConversation: (id: number) =>
    request<ConversationDetail>(`/conversations/${id}`),

  renameConversation: (id: number, title: string) =>
    request<Conversation>(`/conversations/${id}`, {
      method: "PUT",
      body: JSON.stringify({ title }),
    }),

  deleteConversation: (id: number) =>
    request<void>(`/conversations/${id}`, { method: "DELETE" }),

  getSettings: () => request<Settings>("/settings"),

  updateSettings: (update: SettingsUpdate) =>
    request<Settings>("/settings", {
      method: "PUT",
      body: JSON.stringify(update),
    }),
};
