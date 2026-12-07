import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import {
  SegmentedControl,
  SettingRow,
  SettingsSection,
  Toggle,
} from "../components/settings/controls";
import { StatusDot } from "../components/common/StatusDot";
import { useSettingsStore } from "../store/useSettingsStore";
import { useTheme, type Theme } from "../store/ThemeProvider";
import { useHealth } from "../hooks/useHealth";
import { getRecognitionCtor } from "../hooks/useVoice";
import {
  aiLabelDetail,
  aiLevel,
  backendLevel,
  dbLevel,
  telegramLabel,
  telegramLevel,
} from "../utils/status";

export function SettingsPage() {
  const navigate = useNavigate();
  const { settings, load, update, saving } = useSettingsStore();
  const { theme, setTheme } = useTheme();
  const { health, reachable } = useHealth();

  useEffect(() => {
    void load();
  }, [load]);

  if (!settings) {
    return (
      <div className="flex h-full items-center justify-center text-slate-500">
        Loading settings…
      </div>
    );
  }

  const { conversation, privacy, ai } = settings;
  const voiceSupported = getRecognitionCtor() !== null;

  return (
    <div className="mx-auto max-w-2xl space-y-6 overflow-y-auto px-4 py-6">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-semibold text-slate-100">Settings</h1>
        <button
          type="button"
          onClick={() => navigate("/")}
          className="text-sm text-slate-400 hover:text-slate-100"
        >
          ← Back to chat
        </button>
      </div>

      <SettingsSection title="Appearance">
        <SettingRow label="Theme" description="How JARVIS looks on this device.">
          <SegmentedControl<Theme>
            label="Theme"
            value={theme}
            onChange={setTheme}
            options={[
              { value: "dark", label: "Dark" },
              { value: "light", label: "Light" },
              { value: "system", label: "System" },
            ]}
          />
        </SettingRow>
      </SettingsSection>

      <SettingsSection title="AI">
        <SettingRow label="Provider" description="The active model provider.">
          <span className="text-sm text-slate-300">{ai.provider}</span>
        </SettingRow>
        <SettingRow label="Model">
          <span className="text-sm text-slate-300">{ai.model}</span>
        </SettingRow>
        <SettingRow
          label="Response style"
          description="How detailed replies should be."
        >
          <SegmentedControl
            label="Response style"
            value={ai.response_style}
            onChange={(response_style) => void update({ ai: { ...ai, response_style } })}
            options={[
              { value: "concise", label: "Concise" },
              { value: "balanced", label: "Balanced" },
              { value: "detailed", label: "Detailed" },
            ]}
          />
        </SettingRow>
      </SettingsSection>

      <SettingsSection title="Voice">
        <SettingRow
          label="Voice activation"
          description={
            voiceSupported
              ? "Listens for “Jarvis” while JARVIS is open in this tab. Say “Jarvis, what’s the time?” or say “Jarvis”, wait for the chime, then ask."
              : "Needs Chrome or Edge (this browser has no speech recognition)."
          }
        >
          <Toggle
            label="Voice activation"
            checked={conversation.wake_word}
            onChange={(wake_word) =>
              void update({ conversation: { ...conversation, wake_word } })
            }
          />
        </SettingRow>
        <SettingRow
          label="Speak replies"
          description="Read every answer aloud. Replies to voice questions are always spoken."
        >
          <Toggle
            label="Speak replies"
            checked={conversation.speak_replies}
            onChange={(speak_replies) =>
              void update({ conversation: { ...conversation, speak_replies } })
            }
          />
        </SettingRow>
        <p className="px-5 py-3 text-xs leading-relaxed text-slate-500">
          Privacy: speech recognition runs in your browser, which sends microphone
          audio to its speech service (Google for Chrome, Microsoft for Edge) to turn
          it into text. With voice activation on, that includes what is said near
          the mic while this page is open. Press <kbd className="rounded bg-base-800 px-1">Esc</kbd> to
          silence JARVIS at any time.
        </p>
      </SettingsSection>

      <SettingsSection title="Conversation">
        <SettingRow label="Enter to send" description="Otherwise use Ctrl+Enter.">
          <Toggle
            label="Enter to send"
            checked={conversation.enter_to_send}
            onChange={(enter_to_send) =>
              void update({ conversation: { ...conversation, enter_to_send } })
            }
          />
        </SettingRow>
        <SettingRow label="Show timestamps">
          <Toggle
            label="Show timestamps"
            checked={conversation.show_timestamps}
            onChange={(show_timestamps) =>
              void update({ conversation: { ...conversation, show_timestamps } })
            }
          />
        </SettingRow>
      </SettingsSection>

      <SettingsSection title="Privacy">
        <SettingRow
          label="Save conversation history"
          description="Store chats in the database."
        >
          <Toggle
            label="Save conversation history"
            checked={privacy.save_history}
            onChange={(save_history) =>
              void update({ privacy: { ...privacy, save_history } })
            }
          />
        </SettingRow>
        <SettingRow
          label="Memory"
          description="Long-term memory is a foundation only in this version."
        >
          <Toggle
            label="Memory enabled"
            checked={privacy.memory_enabled}
            onChange={(memory_enabled) =>
              void update({ privacy: { ...privacy, memory_enabled } })
            }
          />
        </SettingRow>
      </SettingsSection>

      <SettingsSection title="System">
        <SettingRow label="Backend">
          <StatusDot level={backendLevel(reachable)} label="Backend" showLabel={false} />
        </SettingRow>
        <SettingRow label="Database">
          <StatusDot level={dbLevel(health, reachable)} label="Database" showLabel={false} />
        </SettingRow>
        <SettingRow label="AI">
          <div className="flex items-center gap-2">
            <span className="text-xs text-slate-400">{aiLabelDetail(health)}</span>
            <StatusDot level={aiLevel(health, reachable)} label="AI" showLabel={false} />
          </div>
        </SettingRow>
        <SettingRow
          label="Telegram"
          description="Set TELEGRAM_BOT_TOKEN in backend/.env to enable."
        >
          <div className="flex items-center gap-2">
            <span className="text-xs text-slate-400">{telegramLabel(health)}</span>
            <StatusDot
              level={telegramLevel(health, reachable)}
              label="Telegram"
              showLabel={false}
            />
          </div>
        </SettingRow>
        <SettingRow label="Application version">
          <span className="text-sm text-slate-300">{settings.system.app_version}</span>
        </SettingRow>
      </SettingsSection>

      <p className="pb-6 text-center text-xs text-slate-600">
        {saving ? "Saving…" : "Changes are saved automatically."}
      </p>
    </div>
  );
}
