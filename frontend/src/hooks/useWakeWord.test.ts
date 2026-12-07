import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Recognition, RecognitionResultEvent } from "./useVoice";
import { useWakeWord } from "./useWakeWord";

/** Fake SpeechRecognition we can "speak" into from the test. */
class FakeRecognition implements Recognition {
  static instances: FakeRecognition[] = [];
  lang = "";
  interimResults = false;
  continuous = false;
  running = false;
  onresult: ((e: RecognitionResultEvent) => void) | null = null;
  onerror: ((e: { error: string }) => void) | null = null;
  onend: (() => void) | null = null;
  constructor() {
    FakeRecognition.instances.push(this);
  }
  start() {
    this.running = true;
  }
  stop() {
    this.end();
  }
  abort() {
    this.end();
  }
  end() {
    if (!this.running) return;
    this.running = false;
    this.onend?.();
  }
  say(text: string) {
    this.onresult?.({ resultIndex: 0, results: [{ isFinal: true, 0: { transcript: text } }] });
  }
}

const latest = () => FakeRecognition.instances[FakeRecognition.instances.length - 1];

beforeEach(() => {
  FakeRecognition.instances = [];
  (window as unknown as { webkitSpeechRecognition: unknown }).webkitSpeechRecognition =
    FakeRecognition;
  vi.useFakeTimers();
});

afterEach(() => {
  delete (window as unknown as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition;
  vi.useRealTimers();
});

function setup(props: { enabled?: boolean; paused?: boolean } = {}) {
  const onCommand = vi.fn();
  const onWake = vi.fn();
  const hook = renderHook(
    ({ enabled, paused }) => useWakeWord({ enabled, paused, onCommand, onWake }),
    { initialProps: { enabled: props.enabled ?? true, paused: props.paused ?? false } },
  );
  return { ...hook, onCommand, onWake };
}

describe("useWakeWord", () => {
  it("does nothing while disabled", () => {
    const { result } = setup({ enabled: false });
    expect(result.current.state).toBe("off");
    expect(FakeRecognition.instances).toHaveLength(0);
  });

  it("listens continuously in English and ignores ordinary speech", () => {
    const { result, onCommand } = setup();
    expect(result.current.state).toBe("standby");
    expect(latest().continuous).toBe(true);
    act(() => latest().say("so I was saying about the weather"));
    expect(onCommand).not.toHaveBeenCalled();
  });

  it("runs a one-shot command: 'Jarvis, <question>'", () => {
    const { onCommand, onWake } = setup();
    act(() => latest().say("Jarvis what time is it"));
    expect(onCommand).toHaveBeenCalledWith("what time is it");
    expect(onWake).not.toHaveBeenCalled();
  });

  it("two-step: 'Jarvis' -> chime -> next sentence is the command", () => {
    const { result, onCommand, onWake } = setup();
    act(() => latest().say("Hey Jarvis"));
    expect(onWake).toHaveBeenCalledTimes(1);
    expect(result.current.state).toBe("command");
    act(() => latest().say("tell me a joke"));
    expect(onCommand).toHaveBeenCalledWith("tell me a joke");
    expect(result.current.state).toBe("standby");
  });

  it("returns to standby if nothing follows the wake word", () => {
    const { result, onCommand } = setup();
    act(() => latest().say("Jarvis"));
    act(() => vi.advanceTimersByTime(8100));
    expect(result.current.state).toBe("standby");
    act(() => latest().say("random chatter"));
    expect(onCommand).not.toHaveBeenCalled();
  });

  it("'never mind' cancels without sending", () => {
    const { onCommand } = setup();
    act(() => latest().say("Jarvis"));
    act(() => latest().say("never mind"));
    expect(onCommand).not.toHaveBeenCalled();
  });

  it("stops listening while paused (e.g. JARVIS speaking) and resumes after", () => {
    const { result, rerender } = setup();
    const first = latest();
    rerender({ enabled: true, paused: true });
    expect(first.running).toBe(false);
    expect(result.current.state).toBe("paused");
    rerender({ enabled: true, paused: false });
    expect(latest()).not.toBe(first);
    expect(latest().running).toBe(true);
    expect(result.current.state).toBe("standby");
  });

  it("restarts automatically when the browser ends the session", () => {
    setup();
    const first = latest();
    act(() => first.end()); // Chrome ends continuous sessions periodically
    act(() => vi.advanceTimersByTime(300));
    expect(latest()).not.toBe(first);
    expect(latest().running).toBe(true);
  });

  it("stops and reports an error when the microphone is blocked", () => {
    const { result } = setup();
    const first = latest();
    act(() => {
      first.onerror?.({ error: "not-allowed" });
      first.end();
    });
    act(() => vi.advanceTimersByTime(5000));
    expect(result.current.state).toBe("error");
    expect(result.current.error).toMatch(/blocked/i);
    expect(FakeRecognition.instances).toHaveLength(1); // no restart loop
  });
});
