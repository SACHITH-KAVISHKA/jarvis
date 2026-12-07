/**
 * Always-on wake word ("Jarvis") using continuous browser speech recognition.
 *
 * States:
 *   off         - feature disabled
 *   unsupported - browser has no SpeechRecognition (e.g. Firefox)
 *   standby     - listening for "Jarvis"
 *   command     - heard "Jarvis" on its own; capturing the next sentence
 *   paused      - JARVIS is thinking/speaking or the mic button is in use
 *   error       - microphone blocked/missing (needs user action)
 *
 * Chrome ends continuous sessions periodically (silence, ~1 minute, network
 * blips), so the listener restarts itself with backoff while enabled.
 */
import { useEffect, useRef, useState } from "react";
import { getRecognitionCtor, recognitionLang, type Recognition } from "./useVoice";
import { isCancelPhrase, parseWakePhrase } from "../utils/wakeWord";

export type WakeState = "off" | "unsupported" | "standby" | "command" | "paused" | "error";

const COMMAND_WINDOW_MS = 8000;

export function useWakeWord({
  enabled,
  paused,
  onCommand,
  onWake,
}: {
  enabled: boolean;
  paused: boolean;
  onCommand: (text: string) => void;
  onWake?: () => void;
}) {
  const supported = getRecognitionCtor() !== null;
  const [state, setState] = useState<WakeState>("off");
  const [error, setError] = useState<string | null>(null);
  const [heard, setHeard] = useState("");

  const recRef = useRef<Recognition | null>(null);
  const modeRef = useRef<"standby" | "command">("standby");
  const commandTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const restartTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const failures = useRef(0);
  const runRef = useRef(false);
  const fatalRef = useRef(false);
  const callbacks = useRef({ onCommand, onWake });
  callbacks.current = { onCommand, onWake };

  const shouldRun = enabled && !paused && supported && !error;

  useEffect(() => {
    // Re-enabling after an error (e.g. permission granted later) clears it.
    if (!enabled) {
      fatalRef.current = false;
      setError(null);
    }
  }, [enabled]);

  useEffect(() => {
    runRef.current = shouldRun;

    const clearTimers = () => {
      if (commandTimer.current) clearTimeout(commandTimer.current);
      if (restartTimer.current) clearTimeout(restartTimer.current);
      commandTimer.current = restartTimer.current = null;
    };

    const toStandby = () => {
      modeRef.current = "standby";
      if (commandTimer.current) clearTimeout(commandTimer.current);
      commandTimer.current = null;
      if (runRef.current) setState("standby");
    };

    const handleFinal = (raw: string) => {
      const text = raw.trim();
      if (!text) return;
      const parsed = parseWakePhrase(text);

      if (modeRef.current === "standby") {
        if (!parsed.detected) return; // ordinary room speech: ignore
        setHeard(text);
        if (parsed.command.length > 1 && !isCancelPhrase(parsed.command)) {
          callbacks.current.onCommand(parsed.command);
          return;
        }
        if (isCancelPhrase(parsed.command)) return;
        // "Jarvis" on its own: chime and wait for the actual request.
        modeRef.current = "command";
        setState("command");
        callbacks.current.onWake?.();
        commandTimer.current = setTimeout(toStandby, COMMAND_WINDOW_MS);
        return;
      }

      // command mode: this sentence is the request ("Jarvis" prefix tolerated).
      const command = parsed.detected ? parsed.command : text;
      if (!command) return; // said "Jarvis" again; keep waiting
      setHeard(text);
      toStandby();
      if (!isCancelPhrase(command)) callbacks.current.onCommand(command);
    };

    const start = () => {
      const Ctor = getRecognitionCtor();
      if (!Ctor || !runRef.current || recRef.current) return;
      const rec = new Ctor();
      rec.lang = recognitionLang(true);
      rec.continuous = true;
      rec.interimResults = false;

      rec.onresult = (e) => {
        failures.current = 0;
        for (let i = e.resultIndex; i < e.results.length; i++) {
          if (e.results[i].isFinal) handleFinal(e.results[i][0].transcript);
        }
      };
      rec.onerror = (e) => {
        if (e.error === "not-allowed" || e.error === "service-not-allowed") {
          fatalRef.current = true;
          setError("Microphone access is blocked. Allow it in the browser's site settings.");
        } else if (e.error === "audio-capture") {
          fatalRef.current = true;
          setError("No microphone was found.");
        } else if (e.error !== "no-speech" && e.error !== "aborted") {
          failures.current += 1; // e.g. "network": retry with backoff
        }
      };
      rec.onend = () => {
        recRef.current = null;
        if (!runRef.current || fatalRef.current) return;
        // Restart quickly after normal ends; back off on repeated failures.
        const delay = failures.current ? Math.min(30000, 1000 * 2 ** failures.current) : 250;
        restartTimer.current = setTimeout(start, delay);
      };

      recRef.current = rec;
      try {
        rec.start();
        setState(modeRef.current);
      } catch {
        recRef.current = null;
        restartTimer.current = setTimeout(start, 1000);
      }
    };

    if (shouldRun) {
      start();
    } else {
      clearTimers();
      modeRef.current = "standby";
      recRef.current?.abort();
      recRef.current = null;
      setState(
        !enabled ? "off" : !supported ? "unsupported" : error ? "error" : "paused",
      );
    }

    return () => {
      runRef.current = false;
      clearTimers();
      recRef.current?.abort();
      recRef.current = null;
    };
  }, [shouldRun, enabled, supported, error]);

  return { state, error, heard, supported };
}
