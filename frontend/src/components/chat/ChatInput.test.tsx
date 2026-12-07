import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ChatInput } from "./ChatInput";

function setup(props: Partial<Parameters<typeof ChatInput>[0]> = {}) {
  const onSend = vi.fn();
  const onStop = vi.fn();
  render(
    <ChatInput
      onSend={onSend}
      onStop={onStop}
      isStreaming={false}
      enterToSend
      {...props}
    />,
  );
  return { onSend, onStop };
}

describe("ChatInput", () => {
  it("sends on Enter when enterToSend is on", async () => {
    const { onSend } = setup();
    const box = screen.getByLabelText("Message JARVIS");
    await userEvent.type(box, "hello{Enter}");
    expect(onSend).toHaveBeenCalledWith("hello");
  });

  it("inserts a newline on Shift+Enter instead of sending", async () => {
    const { onSend } = setup();
    const box = screen.getByLabelText("Message JARVIS");
    await userEvent.type(box, "line{Shift>}{Enter}{/Shift}two");
    expect(onSend).not.toHaveBeenCalled();
  });

  it("does not send empty/whitespace messages", async () => {
    const { onSend } = setup();
    const box = screen.getByLabelText("Message JARVIS");
    await userEvent.type(box, "   {Enter}");
    expect(onSend).not.toHaveBeenCalled();
  });

  it("shows a Stop button while streaming and calls onStop", async () => {
    const { onStop } = setup({ isStreaming: true });
    const stop = screen.getByRole("button", { name: /stop/i });
    await userEvent.click(stop);
    expect(onStop).toHaveBeenCalled();
  });
});
