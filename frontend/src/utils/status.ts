import type { StatusLevel } from "../components/common/StatusDot";
import type { Health } from "../types";

/** Map raw health strings to a display level. */
export function dbLevel(health: Health | null, reachable: boolean): StatusLevel {
  if (!reachable || !health) return "offline";
  return health.database === "connected" ? "online" : "offline";
}

export function backendLevel(reachable: boolean): StatusLevel {
  return reachable ? "online" : "offline";
}

export function aiLevel(health: Health | null, reachable: boolean): StatusLevel {
  if (!reachable || !health) return "offline";
  switch (health.ai_provider) {
    case "ready":
      return "online";
    case "mock":
      return "warn"; // works, but it's a development stand-in
    case "not_configured":
    case "error":
    default:
      return "offline";
  }
}

export function telegramLevel(health: Health | null, reachable: boolean): StatusLevel {
  if (!reachable || !health) return "offline";
  switch (health.telegram) {
    case "connected":
      return "online";
    case "connecting":
      return "warn";
    default:
      return "offline";
  }
}

export function telegramLabel(health: Health | null): string {
  switch (health?.telegram) {
    case "connected":
      return "Connected";
    case "connecting":
      return "Connecting";
    case "error":
      return "Error";
    default:
      return "Off";
  }
}

export function aiLabelDetail(health: Health | null): string {
  if (!health) return "Unknown";
  switch (health.ai_provider) {
    case "ready":
      return "Ready";
    case "mock":
      return "Mock (dev)";
    case "not_configured":
      return "Not configured";
    case "error":
      return "Key rejected / unreachable";
    default:
      return health.ai_provider;
  }
}
