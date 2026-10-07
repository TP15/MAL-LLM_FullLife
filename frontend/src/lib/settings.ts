// Models, API keys and supervisor name (UI spec §5, §7, §10; ADR D-029).
//
// Keys are kept only in this browser: in localStorage when "Remember keys on this device" is on
// (the behaviour of the original MAL-LLM frontend), otherwise in sessionStorage. They are sent with
// each LLM-calling request in the X-LLM-Api-Key header and never stored on the server.

export interface ProviderSettings {
  apiKey: string;
  mainModel: string;
  lightModel: string;
}

export interface UISettings {
  activeProvider: string;
  providers: Record<string, ProviderSettings>;
  rememberKeys: boolean;
  supervisor: string;
}

export const LEGACY_KEY = "mal-llm-api-key"; // the original frontend's Gemini key
const PREFS = "mal-copilot-settings";
const KEYS = "mal-copilot-keys";

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

function read<T>(store: Store | undefined, name: string): T | null {
  try {
    const raw = store?.getItem(name);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

export const DEFAULT_SETTINGS: UISettings = { activeProvider: "", providers: {}, rememberKeys: true, supervisor: "" };

export function loadSettings(local: Store | undefined, session: Store | undefined): UISettings {
  const prefs = read<Omit<UISettings, "providers"> & { models?: Record<string, { mainModel: string; lightModel: string }> }>(
    local,
    PREFS,
  );
  const rememberKeys = prefs?.rememberKeys ?? true;
  const keys = read<Record<string, string>>(rememberKeys ? local : session, KEYS) ?? {};
  const legacy = local?.getItem(LEGACY_KEY);
  if (legacy && !keys.gemini) keys.gemini = legacy; // migrate the original frontend's key (§5)
  const providers: Record<string, ProviderSettings> = {};
  const names = new Set([...Object.keys(prefs?.models ?? {}), ...Object.keys(keys)]);
  for (const name of names) {
    providers[name] = {
      apiKey: keys[name] ?? "",
      mainModel: prefs?.models?.[name]?.mainModel ?? "",
      lightModel: prefs?.models?.[name]?.lightModel ?? "",
    };
  }
  return {
    activeProvider: prefs?.activeProvider ?? "",
    providers,
    rememberKeys,
    supervisor: prefs?.supervisor ?? "",
  };
}

export function saveSettings(settings: UISettings, local: Store | undefined, session: Store | undefined): void {
  const models: Record<string, { mainModel: string; lightModel: string }> = {};
  const keys: Record<string, string> = {};
  for (const [name, p] of Object.entries(settings.providers)) {
    models[name] = { mainModel: p.mainModel, lightModel: p.lightModel };
    if (p.apiKey) keys[name] = p.apiKey;
  }
  local?.setItem(
    PREFS,
    JSON.stringify({ activeProvider: settings.activeProvider, rememberKeys: settings.rememberKeys, supervisor: settings.supervisor, models }),
  );
  const [target, other] = settings.rememberKeys ? [local, session] : [session, local];
  target?.setItem(KEYS, JSON.stringify(keys));
  other?.removeItem(KEYS);
  local?.removeItem(LEGACY_KEY); // migrated
}

export function clearKeys(local: Store | undefined, session: Store | undefined): void {
  local?.removeItem(KEYS);
  session?.removeItem(KEYS);
  local?.removeItem(LEGACY_KEY);
}

/** Headers for an LLM-calling request (UI spec §10). Empty when no provider is chosen. */
export function llmHeaders(settings: UISettings): Record<string, string> {
  const provider = settings.activeProvider;
  if (!provider) return {};
  const p = settings.providers[provider];
  const headers: Record<string, string> = { "X-LLM-Provider": provider };
  if (p?.mainModel) headers["X-LLM-Model"] = p.mainModel;
  if (p?.lightModel) headers["X-LLM-Light-Model"] = p.lightModel;
  if (p?.apiKey) headers["X-LLM-Api-Key"] = p.apiKey;
  return headers;
}

/** True when LLM actions are possible: the provider has a key or the server has credentials. */
export function llmReady(settings: UISettings, serverCredentials: (provider: string) => boolean): boolean {
  const provider = settings.activeProvider;
  if (!provider) return false;
  return Boolean(settings.providers[provider]?.apiKey) || serverCredentials(provider);
}
