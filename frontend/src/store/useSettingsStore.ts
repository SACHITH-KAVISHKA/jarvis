import { create } from "zustand";
import { api } from "../services/api";
import type { Settings, SettingsUpdate } from "../types";

interface SettingsState {
  settings: Settings | null;
  loading: boolean;
  saving: boolean;
  load: () => Promise<void>;
  update: (patch: SettingsUpdate) => Promise<void>;
}

export const useSettingsStore = create<SettingsState>((set, get) => ({
  settings: null,
  loading: false,
  saving: false,

  async load() {
    if (get().settings || get().loading) return;
    set({ loading: true });
    try {
      const settings = await api.getSettings();
      set({ settings });
    } finally {
      set({ loading: false });
    }
  },

  async update(patch) {
    set({ saving: true });
    try {
      const settings = await api.updateSettings(patch);
      set({ settings });
    } finally {
      set({ saving: false });
    }
  },
}));
