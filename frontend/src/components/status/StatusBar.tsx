import { StatusDot } from "../common/StatusDot";
import type { Health } from "../../types";
import {
  aiLabelDetail,
  aiLevel,
  backendLevel,
  dbLevel,
  telegramLabel,
  telegramLevel,
} from "../../utils/status";

/**
 * Bottom status bar. Every indicator is derived from real /api/health data —
 * nothing here is hard-coded. When the backend is unreachable, all show offline.
 */
export function StatusBar({
  health,
  reachable,
}: {
  health: Health | null;
  reachable: boolean;
}) {
  return (
    <footer
      className="flex shrink-0 items-center gap-4 overflow-x-auto border-t border-base-800 bg-base-900 px-4 py-2 text-xs"
      aria-label="System status"
    >
      <StatusDot level={backendLevel(reachable)} label="Backend" />
      <StatusDot level={dbLevel(health, reachable)} label="Database" />
      <StatusDot level={aiLevel(health, reachable)} label={`AI · ${aiLabelDetail(health)}`} />
      <StatusDot
        level={telegramLevel(health, reachable)}
        label={`Telegram · ${telegramLabel(health)}`}
      />
      <span className="ml-auto shrink-0 text-slate-500">
        v{health?.version ?? "—"}
      </span>
    </footer>
  );
}
