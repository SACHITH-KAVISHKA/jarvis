/**
 * Wake-word parsing for "Jarvis".
 *
 * Speech recognisers sometimes mis-hear the name, so a few close spellings are
 * accepted. Deliberately NOT accepted: different real words such as "Travis" or
 * "service", which would cause false activations.
 *
 *   "Jarvis, what time is it?"  -> { detected: true,  command: "what time is it?" }
 *   "hey jarvis"                -> { detected: true,  command: "" }  (then listen)
 *   "what a nice day"           -> { detected: false, command: "" }
 */
const WAKE_PATTERN =
  /(?:\b(?:hey|hi|hello|ok|okay|yo)\b[\s,]*)?\b(?:jarvis|jarviss|jarvas|jarves|javis|jervis|jarvus)\b[\s,.!?:;-]*/i;

export interface WakeParse {
  detected: boolean;
  command: string;
}

export function parseWakePhrase(transcript: string): WakeParse {
  const match = WAKE_PATTERN.exec(transcript);
  if (!match) return { detected: false, command: "" };
  const command = transcript
    .slice(match.index + match[0].length)
    .trim()
    .replace(/^[,.!?;:-]+\s*/, "");
  return { detected: true, command };
}

/** Phrases that mean "never mind" right after the wake word. */
export function isCancelPhrase(text: string): boolean {
  return /^(never ?mind|cancel|nothing|stop|forget it)[.!]?$/i.test(text.trim());
}
