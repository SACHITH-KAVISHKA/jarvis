import { Markdown } from "./Markdown";
import type { ChatMessage } from "../../types";

function formatTime(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function MessageBubble({
  message,
  showTimestamp,
}: {
  message: ChatMessage;
  showTimestamp: boolean;
}) {
  const isUser = message.role === "user";

  return (
    <div
      className={`flex animate-fade-in gap-3 ${isUser ? "justify-end" : "justify-start"}`}
    >
      {!isUser && (
        <div
          className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-md bg-accent-500/15 text-accent-400"
          aria-hidden="true"
        >
          <span className="h-1.5 w-1.5 rounded-full bg-accent-400" />
        </div>
      )}

      <div className={`max-w-[85%] sm:max-w-[75%] ${isUser ? "items-end" : ""}`}>
        <div
          className={`rounded-2xl px-4 py-2.5 ${
            isUser
              ? "bg-accent-500 text-white"
              : message.error
                ? "border border-offline/40 bg-offline/10 text-slate-200"
                : "bg-base-800 text-slate-200"
          }`}
        >
          {message.pending && message.content === "" ? (
            <ThinkingDots />
          ) : isUser ? (
            <p className="whitespace-pre-wrap break-words text-[0.95rem]">
              {message.content}
            </p>
          ) : (
            <Markdown content={message.content} />
          )}
          {message.pending && message.content !== "" && (
            <span className="ml-0.5 inline-block h-4 w-1.5 translate-y-0.5 animate-blink bg-accent-400" />
          )}
        </div>
        {showTimestamp && !message.pending && message.created_at && (
          <div
            className={`mt-1 text-[0.7rem] text-slate-500 ${isUser ? "text-right" : ""}`}
          >
            {formatTime(message.created_at)}
          </div>
        )}
      </div>
    </div>
  );
}

function ThinkingDots() {
  return (
    <div className="flex items-center gap-1 py-1" aria-label="JARVIS is responding">
      <span className="sr-only">JARVIS is responding…</span>
      {[0, 1, 2].map((i) => (
        <span
          key={i}
          className="h-1.5 w-1.5 animate-blink rounded-full bg-slate-400"
          style={{ animationDelay: `${i * 0.15}s` }}
        />
      ))}
    </div>
  );
}
