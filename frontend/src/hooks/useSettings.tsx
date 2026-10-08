import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, setLLMHeaderSource } from "@/lib/api";
import { clearKeys, DEFAULT_SETTINGS, llmHeaders, llmReady, loadSettings, saveSettings, type UISettings } from "@/lib/settings";
import type { ModelCatalogue, ProviderInfo } from "@/lib/types";

interface SettingsContextValue {
  settings: UISettings;
  update: (change: (s: UISettings) => UISettings) => void;
  clearAllKeys: () => void;
  catalogue: ModelCatalogue | undefined;
  /** the model list could not be loaded (server error) */
  catalogueError: Error | null;
  retryCatalogue: () => void;
  provider: ProviderInfo | undefined;
  mainModel: string;
  lightModel: string;
  /** LLM actions possible (key present or server credentials) */
  ready: boolean;
  open: boolean;
  setOpen: (open: boolean) => void;
}

const SettingsContext = createContext<SettingsContextValue | null>(null);

const storage = () => (typeof window === "undefined" ? [undefined, undefined] : [window.localStorage, window.sessionStorage]) as [
  Storage | undefined,
  Storage | undefined,
];

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [settings, setSettings] = useState<UISettings>(() => {
    try {
      return loadSettings(...storage());
    } catch {
      return DEFAULT_SETTINGS;
    }
  });
  const [open, setOpen] = useState(false);
  const {
    data: catalogue,
    error: catalogueError,
    refetch: refetchCatalogue,
  } = useQuery({ queryKey: ["models"], queryFn: api.models, staleTime: Infinity });

  // Default provider and models come from the server's catalogue (never hard-coded in the UI).
  const effective = useMemo<UISettings>(() => {
    if (!catalogue) return settings;
    const providers = { ...settings.providers };
    for (const p of catalogue.providers) {
      const current = providers[p.id] ?? { apiKey: "", mainModel: "", lightModel: "" };
      providers[p.id] = {
        ...current,
        mainModel: p.models.includes(current.mainModel) ? current.mainModel : p.default_main,
        lightModel: p.models.includes(current.lightModel) ? current.lightModel : p.default_light,
      };
    }
    const known = catalogue.providers.some((p) => p.id === settings.activeProvider);
    return { ...settings, providers, activeProvider: known ? settings.activeProvider : catalogue.default.provider };
  }, [catalogue, settings]);

  useEffect(() => {
    try {
      saveSettings(effective, ...storage());
    } catch {
      /* storage blocked: settings live for this page only */
    }
    setLLMHeaderSource(() => (catalogue?.client_selection === false ? {} : llmHeaders(effective)));
  }, [effective, catalogue]);

  const update = useCallback((change: (s: UISettings) => UISettings) => setSettings((s) => change(s)), []);
  const clearAllKeys = useCallback(() => {
    clearKeys(...storage());
    setSettings((s) => ({
      ...s,
      providers: Object.fromEntries(Object.entries(s.providers).map(([k, v]) => [k, { ...v, apiKey: "" }])),
    }));
  }, []);

  const provider = catalogue?.providers.find((p) => p.id === effective.activeProvider);
  const value: SettingsContextValue = {
    settings: effective,
    update,
    clearAllKeys,
    catalogue,
    catalogueError: catalogueError as Error | null,
    retryCatalogue: () => void refetchCatalogue(),
    provider,
    mainModel: effective.providers[effective.activeProvider]?.mainModel ?? "",
    lightModel: effective.providers[effective.activeProvider]?.lightModel ?? "",
    ready: catalogue !== undefined && llmReady(effective, (id) => catalogue.providers.find((p) => p.id === id)?.server_credentials ?? false),
    open,
    setOpen,
  };
  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>;
}

export function useSettings(): SettingsContextValue {
  const value = useContext(SettingsContext);
  if (!value) throw new Error("useSettings outside SettingsProvider");
  return value;
}
