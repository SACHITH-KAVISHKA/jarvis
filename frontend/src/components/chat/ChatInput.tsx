import { useRef, useState, type KeyboardEvent } from "react";
import { MicIcon, SendIcon, StopIcon } from "../common/Icons";
import { useSpeechRecognition } from "../../hooks/useVoice";

export function ChatInput({
  onSend,
  onStop,
  isStreaming,
  enterToSend,
  disabled,
}: {
  /** `viaVoice` is true when the text came from the microphone. */
  onSend: (text: string, viaVoice?: boolean) => void;
  onStop: () => void;
  isStreaming: boolean;
  enterToSend: boolean;
  disabled?: boolean;
}) {
  const [value, setValue] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  // Hands-free: when you stop talking, the transcript is sent automatically.
  const voice = useSpeechRecognition((text) => onSend(text, true));

  const resize = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  };

  const submit = () => {
    const text = value.trim();
    if (!text || isStreaming) return;
    onSend(text);
    setValue("");
    requestAnimationFrame(resize);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    const wantsSend = enterToSend
      ? e.key === "Enter" && !e.shiftKey
      : e.key === "Enter" && (e.ctrlKey || e.metaKey);
    if (wantsSend) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="border-t border-base-800 bg-base-900 px-4 py-3">
      <div className="mx-auto flex max-w-3xl items-end gap-2">
        <button
          type="button"
          onClick={voice.listening ? voice.stop : voice.start}
          disabled={!voice.supported || isStreaming || disabled}
          aria-pressed={voice.listening}
          className={`mb-1 shrink-0 rounded-lg p-2 transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
            voice.listening
              ? "bg-offline/15 text-offline"
              : "text-slate-400 hover:bg-base-800 hover:text-slate-100"
          }`}
          title={
            !voice.supported
              ? "Voice input needs Chrome or Edge"
              : voice.listening
                ? "Listening… click to stop"
                : "Talk to JARVIS"
          }
          aria-label={voice.listening ? "Stop listening" : "Start voice input"}
        >
          <MicIcon className={voice.listening ? "animate-blink" : undefined} />
        </button>

        <div className="flex flex-1 items-end rounded-xl border border-base-700 bg-base-850 focus-within:border-accent-500">
          <label htmlFor="chat-input" className="sr-only">
            Message JARVIS
          </label>
          <textarea
            id="chat-input"
            ref={textareaRef}
            rows={1}
            value={voice.listening ? voice.interim : value}
            readOnly={voice.listening}
            onChange={(e) => {
              setValue(e.target.value);
              resize();
            }}
            onKeyDown={handleKeyDown}
            placeholder={voice.listening ? "Listening…" : "Ask JARVIS…"}
            disabled={disabled}
            className="max-h-[200px] flex-1 resize-none bg-transparent px-3 py-2.5 text-[0.95rem] text-slate-100 placeholder:text-slate-500 focus:outline-none"
          />
        </div>

        {isStreaming ? (
          <button
            type="button"
            onClick={onStop}
            className="mb-0.5 flex shrink-0 items-center gap-1.5 rounded-lg bg-base-700 px-3 py-2.5 text-sm font-medium text-slate-100 hover:bg-base-600"
          >
            <StopIcon width={16} height={16} />
            Stop
          </button>
        ) : (
          <button
            type="button"
            onClick={submit}
            disabled={!value.trim() || disabled}
            className="mb-0.5 flex shrink-0 items-center justify-center rounded-lg bg-accent-500 p-2.5 text-white transition-colors hover:bg-accent-600 disabled:cursor-not-allowed disabled:opacity-40"
            aria-label="Send message"
          >
            <SendIcon width={18} height={18} />
          </button>
        )}
      </div>
      <p className="mx-auto mt-2 max-w-3xl text-center text-[0.7rem] text-slate-600">
        {voice.error ? (
          <span className="text-offline" role="alert">
            {voice.error}
          </span>
        ) : voice.listening ? (
          "Listening… stop talking to send"
        ) : enterToSend ? (
          "Enter to send · Shift+Enter for a new line"
        ) : (
          "Ctrl+Enter to send"
        )}
      </p>
    </div>
  );
}
