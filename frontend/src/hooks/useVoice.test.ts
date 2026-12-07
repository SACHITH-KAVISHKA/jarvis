import { describe, expect, it } from "vitest";
import { toSpeakable } from "./useVoice";

describe("toSpeakable", () => {
  it("strips markdown so replies sound natural when read aloud", () => {
    const md = "## Steps\n\n- **First**, open [the docs](https://x.y)\n- Run `npm test`";
    expect(toSpeakable(md)).toBe("Steps First, open the docs Run npm test");
  });

  it("replaces code blocks instead of reading code aloud", () => {
    const md = "Here you go:\n```python\nprint('hi')\n```\nDone.";
    expect(toSpeakable(md)).toBe("Here you go: (code shown on screen) Done.");
  });
});

describe("chunkForSpeech", () => {
  it("keeps short text as one chunk", async () => {
    const { chunkForSpeech } = await import("./useVoice");
    expect(chunkForSpeech("Hello there. How are you?")).toEqual(["Hello there. How are you?"]);
  });

  it("splits long replies into sentence chunks under the limit", async () => {
    const { chunkForSpeech } = await import("./useVoice");
    const text = Array.from({ length: 12 }, (_, i) => `This is sentence number ${i + 1}.`).join(" ");
    const chunks = chunkForSpeech(text, 80);
    expect(chunks.length).toBeGreaterThan(1);
    expect(chunks.every((c) => c.length <= 80)).toBe(true);
    expect(chunks.join(" ")).toBe(text);
  });
});

describe("speech edge cases", () => {
  it("reads identifiers and file names sensibly", async () => {
    const { toSpeakable, chunkForSpeech } = await import("./useVoice");
    const spoken = toSpeakable("Add AI_API_KEY to backend/.env and restart.");
    expect(spoken).toBe("Add AI API KEY to backend/.env and restart.");
    expect(chunkForSpeech("Use version 3.5 now. Then edit backend/.env please.")).toEqual([
      "Use version 3.5 now. Then edit backend/.env please.",
    ]);
  });
});
