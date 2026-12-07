import { useEffect, useRef } from "react";
import { ChatInput } from "../components/chat/ChatInput";
import { ActionChip } from "../components/chat/ActionChip";
import { MessageBubble } from "../components/chat/MessageBubble";
import { WelcomeScreen } from "../components/chat/WelcomeScreen";
import { useChatStore } from "../store/useChatStore";
import { useSettingsStore } from "../store/useSettingsStore";
import { speak, stopSpeaking } from "../hooks/useVoice";

export function ChatPage() {
  const {
    messages,
    isStreaming,
    loadingConversation,
    sendMessage,
    stopGeneration,
    retryLast,
    lastViaVoice,
  } = useChatStore();
  const { settings, load } = useSettingsStore();
  const scrollRef = useRef<HTMLDivElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    void load();
  }, [load]);

  // Keep the newest message in view while streaming.
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  const speakReplies = settings?.conversation.speak_replies ?? false;
  const spokenIds = useRef(new Set<number | string>());

  // Read a finished reply aloud when the question was spoken, or when the user
  // turned on "Speak replies". Each message is spoken at most once.
  useEffect(() => {
    if (loadingConversation) return; // history being loaded, not a new reply
    const last = messages[messages.length - 1];
    if (!last || last.role !== "assistant" || last.pending) return;
    if (spokenIds.current.has(last.id)) return;
    spokenIds.current.add(last.id);
    if (!(lastViaVoice || speakReplies)) return;
    // Speak completed replies, and errors too when the question was spoken so a
    // hands-free user isn't left waiting in silence. "(stopped)" stays quiet.
    if (typeof last.id === "number" || (last.error && lastViaVoice)) speak(last.content);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [messages, lastViaVoice, speakReplies]);

  // Mark already-loaded history as spoken so opening a chat does not read it out.
  useEffect(() => {
    if (loadingConversation) return;
    messages.forEach((m) => spokenIds.current.add(m.id));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadingConversation]);

  useEffect(() => () => stopSpeaking(), []);

  const showTimestamps = settings?.conversation.show_timestamps ?? true;
  const enterToSend = settings?.conversation.enter_to_send ?? true;

  const lastMessage = messages[messages.length - 1];
  const showRetry =
    !isStreaming && lastMessage?.role === "assistant" && lastMessage.error;

  const isEmpty = messages.length === 0 && !loadingConversation;

  return (
    <div className="flex h-full flex-col">
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto">
        {isEmpty ? (
          <WelcomeScreen onPick={(text) => void sendMessage(text)} />
        ) : (
          <div className="mx-auto max-w-3xl space-y-5 px-4 py-6">
            {messages.map((m) =>
              m.role === "tool" ? (
                <ActionChip key={m.id} message={m} />
              ) : (
                <MessageBubble key={m.id} message={m} showTimestamp={showTimestamps} />
              ),
            )}

            {showRetry && (
              <div className="flex justify-start">
                <button
                  type="button"
                  onClick={() => void retryLast()}
                  className="rounded-lg border border-base-700 bg-base-800 px-3 py-1.5 text-sm text-slate-200 hover:bg-base-700"
                >
                  Retry
                </button>
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        )}
      </div>

      <ChatInput
        onSend={(text, viaVoice) => void sendMessage(text, viaVoice)}
        onStop={() => {
          stopSpeaking();
          stopGeneration();
        }}
        isStreaming={isStreaming}
        enterToSend={enterToSend}
      />
    </div>
  );
}
