/**
 * Voice I/O using the browser's built-in Web Speech API.
 *
 * - Speech-to-text: SpeechRecognition (Chrome / Edge). Not available in Firefox.
 * - Text-to-speech: speechSynthesis (all modern browsers).
 *
 * PRIVACY: Chrome sends microphone audio to Google's speech service (Edge to
 * Microsoft's) for recognition. Nothing is faked: `supported` reflects what this
 * browser can actually do.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { create } from "zustand";

// ---- Minimal typings (the Web Speech API is not in TypeScript's DOM lib) ----
export interface RecognitionResultEvent {
  resultIndex: number;
  results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }>;
}
export interface Recognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onresult: ((e: RecognitionResultEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  onstart?: (() => void) | null;
}
export type RecognitionCtor = new () => Recognition;

export function getRecognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as {
    SpeechRecognition?: RecognitionCtor;
    webkitSpeechRecognition?: RecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

/** Recognition language: the browser's, but English if the wake word must match. */
export function recognitionLang(requireEnglish = false): string {
  const lang = (typeof navigator !== "undefined" && navigator.language) || "en-US";
  if (requireEnglish && !lang.toLowerCase().startsWith("en")) return "en-US";
  return lang;
}

/**
 * Shared voice state. Only one SpeechRecognition can run at a time in Chrome, and
 * the wake-word listener must pause while JARVIS speaks (or it hears itself).
 */
interface SpeechState {
  speaking: boolean;
  micActive: boolean;
}
export const useSpeechStore = create<SpeechState>(() => ({
  speaking: false,
  micActive: false,
}));

// ---------------------------------------------------------------- mic button

export function useSpeechRecognition(onFinal: (text: string) => void) {
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<string | null>(null);
  const recRef = useRef<Recognition | null>(null);
  const onFinalRef = useRef(onFinal);
  onFinalRef.current = onFinal;
  const supported = getRecognitionCtor() !== null;

  useEffect(() => {
    useSpeechStore.setState({ micActive: listening });
  }, [listening]);

  const stop = useCallback(() => {
    recRef.current?.stop();
  }, []);

  const start = useCallback(() => {
    const Ctor = getRecognitionCtor();
    if (!Ctor) return;
    stopSpeaking(); // don't transcribe JARVIS talking over you
    const rec = new Ctor();
    rec.lang = recognitionLang();
    rec.interimResults = true;
    rec.continuous = false; // one utterance, then auto-stop (hands-free send)
    let finalText = "";

    rec.onresult = (e) => {
      let live = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) finalText += r[0].transcript;
        else live += r[0].transcript;
      }
      setInterim(finalText + live);
    };
    rec.onerror = (e) => {
      setError(
        e.error === "not-allowed"
          ? "Microphone permission was denied."
          : e.error === "no-speech" || e.error === "aborted"
            ? null
            : `Voice input error: ${e.error}`,
      );
    };
    rec.onend = () => {
      setListening(false);
      setInterim("");
      recRef.current = null;
      const text = finalText.trim();
      if (text) onFinalRef.current(text);
    };

    setError(null);
    recRef.current = rec;
    setListening(true);
    rec.start();
  }, []);

  useEffect(() => () => recRef.current?.abort(), []);

  return { supported, listening, interim, error, start, stop };
}

// ------------------------------------------------------------ text-to-speech

/** Turn Markdown into something pleasant to listen to. */
export function toSpeakable(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, " (code shown on screen) ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/^\s*\|.*\|\s*$/gm, "")
    .replace(/(\w)_(?=\w)/g, "$1 ") // AI_API_KEY -> "AI API KEY", not "AIAPIKEY"
    .replace(/[*_~>#]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Split into sentence-sized pieces. Chrome's Google voices silently stop after
 * ~15 seconds of a single utterance, so long replies are queued as chunks.
 */
export function chunkForSpeech(text: string, max = 220): string[] {
  // Only split where punctuation is followed by whitespace, so "backend/.env",
  // "3.5" or "e.g." inside a sentence are not treated as sentence ends.
  const sentences = text.split(/(?<=[.!?]["')\]]*)\s+/);
  const chunks: string[] = [];
  let current = "";
  for (const raw of sentences) {
    const s = raw.trim();
    if (!s) continue;
    if ((current + " " + s).trim().length <= max) {
      current = (current + " " + s).trim();
      continue;
    }
    if (current) chunks.push(current);
    if (s.length <= max) {
      current = s;
    } else {
      // A single very long sentence: break on commas/spaces.
      let rest = s;
      while (rest.length > max) {
        let cut = rest.lastIndexOf(", ", max);
        if (cut < max / 2) cut = rest.lastIndexOf(" ", max);
        if (cut <= 0) cut = max;
        chunks.push(rest.slice(0, cut + 1).trim());
        rest = rest.slice(cut + 1).trim();
      }
      current = rest;
    }
  }
  if (current) chunks.push(current);
  return chunks;
}

function pickVoice(): SpeechSynthesisVoice | undefined {
  const voices = window.speechSynthesis.getVoices();
  // Prefer a calm British English voice when one is installed; else any English.
  const preferred = [/Google UK English Male/i, /Microsoft (Ryan|George)/i, /en-GB/i, /^en/i];
  for (const pattern of preferred) {
    const v = voices.find((voice) => pattern.test(voice.name) || pattern.test(voice.lang));
    if (v) return v;
  }
  return voices[0];
}

export const speechSupported = () =>
  typeof window !== "undefined" && "speechSynthesis" in window;

let watchdog: ReturnType<typeof setInterval> | null = null;
let speakToken = 0;

function setSpeaking(speaking: boolean) {
  useSpeechStore.setState({ speaking });
  if (!speaking && watchdog) {
    clearInterval(watchdog);
    watchdog = null;
  }
}

export function speak(markdown: string): void {
  if (!speechSupported()) return;
  const text = toSpeakable(markdown);
  if (!text) return;
  const synth = window.speechSynthesis;
  synth.cancel();
  const token = ++speakToken;
  const chunks = chunkForSpeech(text);
  const voice = pickVoice();

  // Flag immediately so the wake-word listener pauses before audio starts.
  setSpeaking(true);
  chunks.forEach((chunk, i) => {
    const u = new SpeechSynthesisUtterance(chunk);
    if (voice) {
      u.voice = voice;
      u.lang = voice.lang;
    }
    u.rate = 1.02;
    const finish = () => {
      if (token === speakToken) setSpeaking(false);
    };
    if (i === chunks.length - 1) u.onend = finish;
    u.onerror = finish;
    synth.speak(u);
  });

  // Safety net: some browsers occasionally never fire `onend`.
  if (watchdog) clearInterval(watchdog);
  let idleTicks = 0;
  watchdog = setInterval(() => {
    if (token !== speakToken) return;
    idleTicks = synth.speaking || synth.pending ? 0 : idleTicks + 1;
    if (idleTicks >= 3) setSpeaking(false);
  }, 500);
}

export function stopSpeaking(): void {
  if (!speechSupported()) return;
  speakToken++;
  window.speechSynthesis.cancel();
  setSpeaking(false);
}

/** Short, quiet two-tone chime confirming the wake word was heard. */
export function playChime(): void {
  try {
    const Ctx =
      window.AudioContext ??
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const now = ctx.currentTime;
    [880, 1320].forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      const t = now + i * 0.09;
      gain.gain.setValueAtTime(0.0001, t);
      gain.gain.exponentialRampToValueAtTime(0.12, t + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.16);
      osc.connect(gain).connect(ctx.destination);
      osc.start(t);
      osc.stop(t + 0.18);
    });
    setTimeout(() => void ctx.close(), 600);
  } catch {
    /* audio is a nicety; never fail because of it */
  }
}
