/** Polls the real backend health endpoint. Status is never hard-coded. */
import { useEffect, useState } from "react";
import { api } from "../services/api";
import type { Health } from "../types";

export function useHealth(intervalMs = 15000) {
  const [health, setHealth] = useState<Health | null>(null);
  const [reachable, setReachable] = useState<boolean>(true);

  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const h = await api.health();
        if (active) {
          setHealth(h);
          setReachable(true);
        }
      } catch {
        if (active) setReachable(false);
      }
    };
    void poll();
    const id = setInterval(poll, intervalMs);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [intervalMs]);

  return { health, reachable };
}
