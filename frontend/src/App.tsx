import { useCallback, useEffect, useState } from "react";
import { Route, Routes, useNavigate } from "react-router-dom";
import { Sidebar } from "./components/sidebar/Sidebar";
import { StatusBar } from "./components/status/StatusBar";
import { TopBar } from "./components/layout/TopBar";
import { WakeWordControl } from "./components/layout/WakeWordControl";
import { ChatPage } from "./pages/ChatPage";
import { SettingsPage } from "./pages/SettingsPage";
import { useHealth } from "./hooks/useHealth";
import { useWakeWord } from "./hooks/useWakeWord";
import { playChime, stopSpeaking, useSpeechStore } from "./hooks/useVoice";
import { useChatStore } from "./store/useChatStore";
import { useSettingsStore } from "./store/useSettingsStore";

export default function App() {
  const { health, reachable } = useHealth();
  const navigate = useNavigate();
  const loadConversations = useChatStore((s) => s.loadConversations);
  const sendMessage = useChatStore((s) => s.sendMessage);
  const isStreaming = useChatStore((s) => s.isStreaming);
  const loadingConversation = useChatStore((s) => s.loadingConversation);
  const { settings, load: loadSettings, update: updateSettings } = useSettingsStore();
  const speaking = useSpeechStore((s) => s.speaking);
  const micActive = useSpeechStore((s) => s.micActive);
  const [sidebarOpen, setSidebarOpen] = useState(false);

  useEffect(() => {
    void loadConversations();
    void loadSettings();
  }, [loadConversations, loadSettings]);

  // ---- Voice activation ("Jarvis, ...") -----------------------------------
  const wakeEnabled = settings?.conversation.wake_word ?? false;
  const onVoiceCommand = useCallback(
    (text: string) => {
      stopSpeaking();
      navigate("/");
      void sendMessage(text, true);
    },
    [navigate, sendMessage],
  );
  const wake = useWakeWord({
    enabled: wakeEnabled,
    // Never listen while JARVIS is talking/thinking (it would hear itself) or
    // while the mic button owns the microphone.
    paused: isStreaming || speaking || micActive || loadingConversation,
    onCommand: onVoiceCommand,
    onWake: playChime,
  });
  const toggleWake = () => {
    if (!settings) return;
    void updateSettings({
      conversation: { ...settings.conversation, wake_word: !wakeEnabled },
    });
  };

  // Escape = "be quiet": stops speech and any reply being generated.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      stopSpeaking();
      if (useChatStore.getState().isStreaming) useChatStore.getState().stopGeneration();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex min-h-0 flex-1">
        {/* Sidebar: persistent on desktop, slide-over drawer on mobile. */}
        <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />

        <div className="flex min-w-0 flex-1 flex-col">
          <TopBar
            reachable={reachable}
            health={health}
            onToggleSidebar={() => setSidebarOpen((v) => !v)}
            voiceControl={
              <WakeWordControl
                enabled={wakeEnabled}
                state={wake.state}
                error={wake.error}
                heard={wake.heard}
                onToggle={toggleWake}
              />
            }
          />
          <main className="min-h-0 flex-1">
            <Routes>
              <Route path="/" element={<ChatPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="*" element={<ChatPage />} />
            </Routes>
          </main>
        </div>
      </div>
      <StatusBar health={health} reachable={reachable} />
    </div>
  );
}
