import type { ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { MenuIcon } from "../common/Icons";
import { StatusDot } from "../common/StatusDot";
import type { Health } from "../../types";
import { backendLevel } from "../../utils/status";

export function TopBar({
  reachable,
  health,
  onToggleSidebar,
  voiceControl,
}: {
  reachable: boolean;
  health: Health | null;
  onToggleSidebar: () => void;
  voiceControl?: ReactNode;
}) {
  const location = useLocation();
  const online = reachable && !!health;

  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-base-800 bg-base-900/80 px-4 backdrop-blur">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={onToggleSidebar}
          className="rounded-md p-1.5 text-slate-400 hover:bg-base-800 hover:text-slate-100 md:hidden"
          aria-label="Toggle navigation"
        >
          <MenuIcon />
        </button>
        <Link to="/" className="flex items-center gap-2">
          <span className="grid h-7 w-7 place-items-center rounded-md bg-accent-500/15 text-accent-400">
            <span className="h-2 w-2 rounded-full bg-accent-400" aria-hidden="true" />
          </span>
          <span className="text-sm font-semibold tracking-[0.2em] text-slate-100">
            JARVIS
          </span>
        </Link>
      </div>

      <div className="flex items-center gap-4">
        {voiceControl}
        <StatusDot
          level={backendLevel(online)}
          label={online ? "System online" : "Offline"}
        />
        {location.pathname !== "/settings" && (
          <Link
            to="/settings"
            className="hidden text-xs text-slate-400 hover:text-slate-100 sm:inline"
          >
            Settings
          </Link>
        )}
      </div>
    </header>
  );
}
