import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MessageBubble } from "./MessageBubble";
import type { ChatMessage } from "../../types";

const base: ChatMessage = {
  id: 1,
  conversation_id: 1,
  role: "assistant",
  content: "",
  created_at: "2026-01-01T10:00:00",
};

describe("MessageBubble", () => {
  it("renders markdown content with code and lists", () => {
    render(
      <MessageBubble
        message={{ ...base, content: "Here is `code` and:\n\n- one\n- two" }}
        showTimestamp={false}
      />,
    );
    expect(screen.getByText("code")).toBeInTheDocument();
    expect(screen.getByText("one")).toBeInTheDocument();
    expect(screen.getByText("two")).toBeInTheDocument();
  });

  it("shows a thinking indicator while pending with no content", () => {
    render(
      <MessageBubble message={{ ...base, content: "", pending: true }} showTimestamp={false} />,
    );
    expect(screen.getByLabelText(/responding/i)).toBeInTheDocument();
  });

  it("renders user messages as plain text", () => {
    render(
      <MessageBubble
        message={{ ...base, role: "user", content: "hello **world**" }}
        showTimestamp={false}
      />,
    );
    // User content is not markdown-parsed, so the asterisks remain literal.
    expect(screen.getByText("hello **world**")).toBeInTheDocument();
  });

  it("shows a timestamp when enabled", () => {
    render(<MessageBubble message={{ ...base, content: "hi" }} showTimestamp />);
    // Some time string is rendered (locale-dependent).
    expect(screen.getByText(/\d{1,2}:\d{2}/)).toBeInTheDocument();
  });
});

describe("ActionChip", () => {
  it("renders a real action from a tool message", async () => {
    const { ActionChip } = await import("./ActionChip");
    render(
      <ActionChip
        message={{
          id: 9,
          conversation_id: 1,
          role: "tool",
          content: JSON.stringify({ tool: "open_application", status: "done", summary: "Opened Spotify" }),
        }}
      />,
    );
    expect(screen.getByText("Opened Spotify")).toBeInTheDocument();
    expect(screen.getByText("Done:")).toBeInTheDocument();
  });
});
