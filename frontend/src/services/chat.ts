/**
 * Streaming chat client.
 *
 * Uses `fetch` with a readable stream (not EventSource) because the endpoint is
 * a POST. Parses Server-Sent Events line-by-line and invokes callbacks. An
 * AbortSignal lets the UI's "Stop" button cancel generation cleanly.
 */
import type { StreamEvent } from "../types";

export interface StreamCallbacks {
  onEvent: (event: StreamEvent) => void;
  onDone?: () => void;
  onError?: (message: string) => void;
}

export async function streamChat(
  body: { conversation_id?: number | null; message: string; channel?: "web" | "voice" },
  callbacks: StreamCallbacks,
  signal: AbortSignal,
): Promise<void> {
  let resp: Response;
  try {
    resp = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") return;
    callbacks.onError?.("Couldn't reach the server. Please try again.");
    return;
  }

  if (!resp.ok || !resp.body) {
    callbacks.onError?.("The AI service is unavailable right now. Please try again.");
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      // SSE frames are separated by a blank line.
      const frames = buffer.split("\n\n");
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const line = frame.split("\n").find((l) => l.startsWith("data: "));
        if (!line) continue;
        try {
          const event = JSON.parse(line.slice(6)) as StreamEvent;
          callbacks.onEvent(event);
        } catch {
          /* ignore malformed frame */
        }
      }
    }
    callbacks.onDone?.();
  } catch (err) {
    if ((err as Error).name === "AbortError") {
      callbacks.onDone?.();
      return;
    }
    callbacks.onError?.("The connection was interrupted. Please try again.");
  } finally {
    reader.releaseLock();
  }
}
