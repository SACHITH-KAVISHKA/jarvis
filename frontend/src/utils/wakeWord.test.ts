import { describe, expect, it } from "vitest";
import { isCancelPhrase, parseWakePhrase } from "./wakeWord";

describe("parseWakePhrase", () => {
  it.each([
    ["Jarvis, what time is it?", "what time is it?"],
    ["hey jarvis what's the weather", "what's the weather"],
    ["OK Jarvis. Tell me a joke", "Tell me a joke"],
    ["javis open my notes", "open my notes"], // common mis-hearing
    ["um so Jarvis remind me", "remind me"],
  ])("detects %j", (input, command) => {
    expect(parseWakePhrase(input)).toEqual({ detected: true, command });
  });

  it("detects the name on its own with an empty command", () => {
    expect(parseWakePhrase("Hey Jarvis")).toEqual({ detected: true, command: "" });
    expect(parseWakePhrase("Jarvis.")).toEqual({ detected: true, command: "" });
  });

  it.each(["what a nice day", "call Travis tomorrow", "customer service please", "jarvisville"])(
    "ignores %j",
    (input) => {
      expect(parseWakePhrase(input).detected).toBe(false);
    },
  );
});

describe("isCancelPhrase", () => {
  it("recognises never mind / cancel", () => {
    expect(isCancelPhrase("never mind")).toBe(true);
    expect(isCancelPhrase("Cancel.")).toBe(true);
    expect(isCancelPhrase("cancel my meeting")).toBe(false);
  });
});
