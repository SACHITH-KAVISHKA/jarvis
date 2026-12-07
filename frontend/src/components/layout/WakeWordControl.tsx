import { MicIcon } from "../common/Icons";
import type { WakeState } from "../../hooks/useWakeWord";

const LABELS: Record<WakeState, string> = {
  off: "Voice activation off",
  unsupported: "Voice needs Chrome or Edge",
  standby: "Say “Jarvis”",
  command: "Listening…",
  paused: "Voice paused",
  error: "Mic blocked",
};

const STYLES: Record<WakeState, string> = {
  off: "border-base-700 text-slate-400 hover:text-slate-100",
  unsupported: "border-base-700 text-slate-500",
  standby: "border-online/40 bg-online/10 text-online",
  command: "border-accent-400 bg-accent-500/20 text-accent-400",
  paused: "border-warn/40 bg-warn/10 text-warn",
  error: "border-offline/40 bg-offline/10 text-offline",
};

/**
 * Top-bar pill showing the always-on wake-word listener's real state.
 * Clicking it turns voice activation on or off (persisted in Settings).
 */
export function WakeWordControl({
  enabled,
  state,
  error,
  heard,
  onToggle,
}: {
  enabled: boolean;
  state: WakeState;
  error: string | null;
  heard: string;
  onToggle: () => void;
}) {
  const live = state === "standby" || state === "command";
  const title =
    state === "error" && error
      ? error
      : state === "paused"
        ? "Paused while JARVIS is thinking or speaking, or while the mic button is in use"
        : enabled
          ? `Voice activation is on. Say "Jarvis, ..." to ask a question.${heard ? ` Last heard: "${heard}"` : ""} Click to turn off.`
          : "Turn on voice activation: JARVIS listens for its name while this page is open.";

  return (
    <button
      type="button"
      onClick={onToggle}
      disabled={state === "unsupported"}
      aria-pressed={enabled}
      title={title}
      className={`flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors disabled:cursor-not-allowed ${STYLES[state]}`}
    >
      <span className="relative flex h-3.5 w-3.5 items-center justify-center" aria-hidden="true">
        {live && (
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-current opacity-30" />
        )}
        <MicIcon width={13} height={13} />
      </span>
      <span className="hidden sm:inline">{LABELS[state]}</span>
      <span className="sr-only sm:hidden">{LABELS[state]}</span>
    </button>
  );
}
