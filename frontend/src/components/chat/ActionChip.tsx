import type { ActionInfo, ChatMessage } from "../../types";

const STYLE: Record<ActionInfo["status"], { icon: string; cls: string; label: string }> = {
  done: { icon: "✓", cls: "border-online/30 bg-online/10 text-online", label: "Done" },
  failed: { icon: "✕", cls: "border-offline/30 bg-offline/10 text-offline", label: "Failed" },
  needs_confirmation: { icon: "?", cls: "border-warn/30 bg-warn/10 text-warn", label: "Needs confirmation" },
  denied: { icon: "⊘", cls: "border-base-600 bg-base-800 text-slate-400", label: "Not permitted" },
};

export function parseAction(message: ChatMessage): ActionInfo | null {
  try {
    const data = JSON.parse(message.content) as Partial<ActionInfo>;
    if (!data.summary || !data.status) return null;
    return { tool: data.tool ?? "", status: data.status, summary: data.summary };
  } catch {
    return null;
  }
}

/** A real action JARVIS performed on the PC (from a `tool` message). */
export function ActionChip({ message }: { message: ChatMessage }) {
  const action = parseAction(message);
  if (!action) return null;
  const style = STYLE[action.status] ?? STYLE.done;
  return (
    <div className="flex animate-fade-in pl-10">
      <span
        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs ${style.cls}`}
        title={`${style.label}: ${action.tool}`}
      >
        <span aria-hidden="true">{style.icon}</span>
        <span className="sr-only">{style.label}:</span>
        {action.summary}
      </span>
    </div>
  );
}
