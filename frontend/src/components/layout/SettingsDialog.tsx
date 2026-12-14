import { useState } from "react";
import { useResetOnOpen } from "@/hooks/useResetOnOpen";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Eye, EyeOff, History, KeyRound, Loader2, ShieldAlert, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { useSettings } from "@/hooks/useSettings";
import { api, ApiError } from "@/lib/api";
import { llmHeaders } from "@/lib/settings";
import type { ProviderInfo } from "@/lib/types";
import { cn } from "@/lib/utils";
import { setTheme, useTheme, type ThemeChoice } from "@/lib/theme";

type Check = { state: "idle" | "running" | "ok" | "fail"; message?: string };

/** Models & API keys (UI spec §5) plus the supervisor name used at the gates (§7). */
export function SettingsDialog() {
  const { open, setOpen, catalogue, catalogueError, retryCatalogue, settings, update, clearAllKeys } = useSettings();
  const [visible, setVisible] = useState<Record<string, boolean>>({});
  const [checks, setChecks] = useState<Record<string, Check>>({});
  const [lastReal, setLastReal] = useState("");
  const replay = catalogue?.providers.find((p) => p.id === "fake");

  /** Replay mode (D-057): the fake provider answers from recorded fixtures; switching back restores the provider used before. */
  const setReplay = (on: boolean) => {
    if (!catalogue) return;
    if (on) {
      if (settings.activeProvider !== "fake") setLastReal(settings.activeProvider);
      update((s) => ({ ...s, activeProvider: "fake" }));
      return;
    }
    const real = catalogue.providers.filter((p) => p.id !== "fake");
    const usable = real.find((p) => Boolean(settings.providers[p.id]?.apiKey) || p.server_credentials);
    const back = real.find((p) => p.id === lastReal) ?? usable ?? real.find((p) => p.id === catalogue.default.provider) ?? real[0];
    if (back) update((s) => ({ ...s, activeProvider: back.id }));
  };

  const setProvider = (id: string, change: Partial<{ apiKey: string; mainModel: string; lightModel: string }>) => {
    update((s) => ({ ...s, providers: { ...s.providers, [id]: { ...{ apiKey: "", mainModel: "", lightModel: "" }, ...s.providers[id], ...change } } }));
    // a key check is only valid for the key and models it was made with
    setChecks(({ [id]: _dropped, ...rest }) => rest);
  };
  // every opening hides the keys again and starts without old check results
  useResetOnOpen(open, () => {
    setVisible({});
    setChecks({});
  });

  const test = async (p: ProviderInfo) => {
    setChecks((c) => ({ ...c, [p.id]: { state: "running" } }));
    try {
      const result = await api.checkKey(llmHeaders({ ...settings, activeProvider: p.id }));
      setChecks((c) => ({ ...c, [p.id]: { state: result.ok ? "ok" : "fail", message: result.message } }));
    } catch (error) {
      setChecks((c) => ({ ...c, [p.id]: { state: "fail", message: error instanceof ApiError ? error.friendly : String(error) } }));
    }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Models & API keys</DialogTitle>
          <DialogDescription>Choose the provider that runs the copilots. Model lists come from the server's allow-list.</DialogDescription>
        </DialogHeader>
        <ThemeRow />
        {!catalogue && catalogueError ? (
          <div role="alert" className="space-y-2 rounded-md border border-error/40 bg-error/10 p-3 text-sm">
            <p className="font-medium text-error">The server could not provide the model list.</p>
            <p className="break-words text-xs text-foreground/80">
              {catalogueError instanceof ApiError ? `${catalogueError.code}: ${catalogueError.message}` : String(catalogueError)}
            </p>
            <p className="text-xs text-muted-foreground">Check the service's configuration and logs in Cloud Run (see docs/deployment_gcp.md).</p>
            <Button variant="outline" size="sm" onClick={retryCatalogue}>
              Try again
            </Button>
          </div>
        ) : !catalogue ? (
          <p className="text-sm text-muted-foreground">Loading models…</p>
        ) : (
          <div className="space-y-5">
            {!catalogue.client_selection && (
              <p className="rounded-md border border-warn/40 bg-warn/10 px-3 py-2 text-sm text-warn">
                This server uses its own configured model ({catalogue.default.provider} · {catalogue.default.main_model}); keys entered here are not used.
              </p>
            )}
            {replay && catalogue.client_selection && (
              <div className={cn("flex items-start justify-between gap-4 rounded-lg border p-4", settings.activeProvider === "fake" ? "border-warn/50 bg-warn/10" : "border-border")}>
                <div className="space-y-1">
                  <Label htmlFor="replay-mode" className="flex items-center gap-1.5">
                    <History className="h-4 w-4" /> Replay mode (fake)
                  </Label>
                  <p className="text-xs text-muted-foreground">
                    The copilots answer from recorded responses instead of calling a model: no key, no cost, the same result every time.
                    Use it for the user study (set <span className="font-mono">replay:e5-study</span>) or a demo. Start a new run after switching: a run
                    keeps the answer source of its first model call, and the server refuses live answers in a replay run (and the reverse).
                  </p>
                </div>
                <Switch id="replay-mode" checked={settings.activeProvider === "fake"} onCheckedChange={setReplay} aria-label="Replay mode" />
              </div>
            )}
            <div className="space-y-2">
              <Label>Active provider</Label>
              <RadioGroup value={settings.activeProvider} onValueChange={(v) => update((s) => ({ ...s, activeProvider: v }))} className="flex flex-wrap gap-4">
                {catalogue.providers.map((p) => (
                  <label key={p.id} className="flex cursor-pointer items-center gap-2 text-sm">
                    <RadioGroupItem value={p.id} id={`provider-${p.id}`} /> {p.label}
                  </label>
                ))}
              </RadioGroup>
            </div>
            {catalogue.providers.map((p) => {
              const cfg = settings.providers[p.id] ?? { apiKey: "", mainModel: p.default_main, lightModel: p.default_light };
              const check = checks[p.id] ?? { state: "idle" };
              return (
                <section key={p.id} className={cn("space-y-3 rounded-lg border border-border p-4", settings.activeProvider === p.id && "border-foreground/40")} aria-label={`${p.label} settings`}>
                  <div className="flex items-center justify-between">
                    <h3 className="font-medium">{p.label}</h3>
                    {p.server_credentials && <span className="text-xs text-muted-foreground">server credentials available – key optional</span>}
                  </div>
                  {p.id !== "fake" && (
                    <div className="space-y-1">
                      <Label htmlFor={`key-${p.id}`} className="flex items-center gap-1">
                        <KeyRound className="h-3.5 w-3.5" /> API key
                      </Label>
                      <div className="flex gap-2">
                        <div className="relative flex-1">
                          <Input
                            id={`key-${p.id}`}
                            type={visible[p.id] ? "text" : "password"}
                            autoComplete="off"
                            value={cfg.apiKey}
                            placeholder={p.id === "gemini" ? "AIza…" : "sk-…"}
                            onChange={(e) => setProvider(p.id, { apiKey: e.target.value.trim() })}
                            className="glass-input pr-10"
                          />
                          <button
                            type="button"
                            className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground"
                            onClick={() => setVisible((v) => ({ ...v, [p.id]: !v[p.id] }))}
                            aria-label={visible[p.id] ? "Hide key" : "Show key"}
                          >
                            {visible[p.id] ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                          </button>
                        </div>
                        <Button variant="outline" onClick={() => test(p)} disabled={check.state === "running" || (!cfg.apiKey && !p.server_credentials)}>
                          {check.state === "running" ? <Loader2 className="h-4 w-4 animate-spin" /> : "Test key"}
                        </Button>
                      </div>
                      {check.state === "ok" && <p className="flex items-center gap-1 text-xs text-ok"><Check className="h-3 w-3" /> valid – {check.message}</p>}
                      {check.state === "fail" && <p className="flex items-center gap-1 text-xs text-error"><X className="h-3 w-3" /> {check.message}</p>}
                      {p.key_help_url && (
                        <a className="text-xs link" href={p.key_help_url} target="_blank" rel="noopener noreferrer">
                          Get a key
                        </a>
                      )}
                    </div>
                  )}
                  {p.id === "fake" ? (
                    <ModelSelect
                      label="Replay set (recorded answers)"
                      models={p.models}
                      value={cfg.mainModel}
                      onChange={(v) => setProvider(p.id, v.startsWith("replay:") ? { mainModel: v, lightModel: v } : { mainModel: v })}
                    />
                  ) : (
                    <div className="grid gap-3 sm:grid-cols-2">
                      <ModelSelect label="Main model (stage generation)" models={p.models} value={cfg.mainModel} onChange={(v) => setProvider(p.id, { mainModel: v })} />
                      <ModelSelect label="Light model (digests, glossary)" models={p.models} value={cfg.lightModel} onChange={(v) => setProvider(p.id, { lightModel: v })} />
                    </div>
                  )}
                </section>
              );
            })}
            <div className="space-y-2 rounded-lg border border-border p-4 text-sm">
              <p className="flex gap-2 text-muted-foreground">
                <ShieldAlert className="h-4 w-4 shrink-0 text-warn" aria-hidden />
                Keys are stored only in this browser and sent with each request. They are never stored on the server or in the LCO. Keys in
                browser storage can be read by any script on this page – switch off "Remember" to keep them for this tab only.
              </p>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="flex items-center gap-2">
                  <Checkbox checked={settings.rememberKeys} onCheckedChange={(v) => update((s) => ({ ...s, rememberKeys: v === true }))} />
                  Remember keys on this device
                </label>
                <Button variant="outline" size="sm" onClick={clearAllKeys}>
                  Clear all keys
                </Button>
              </div>
            </div>
            <SignOut />
            <div className="space-y-1">
              <Label htmlFor="supervisor">Supervisor name (recorded with every gate decision)</Label>
              <Input id="supervisor" value={settings.supervisor} onChange={(e) => update((s) => ({ ...s, supervisor: e.target.value }))} placeholder="e.g. A. Analyst" className="glass-input" />
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function ModelSelect({ label, models, value, onChange }: { label: string; models: string[]; value: string; onChange: (v: string) => void }) {
  return (
    <div className="space-y-1">
      <Label className="text-xs text-muted-foreground">{label}</Label>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger className="font-mono text-xs">
          <SelectValue placeholder="choose a model" />
        </SelectTrigger>
        <SelectContent>
          {models.map((m) => (
            <SelectItem key={m} value={m} className="font-mono text-xs">
              {m}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

/** Sign out of a deployment protected by an access code (D-033). */
function SignOut() {
  const client = useQueryClient();
  const { data } = useQuery({ queryKey: ["session"], queryFn: api.session, staleTime: Infinity });
  if (!data?.required) return null;
  return (
    <div className="flex items-center justify-between rounded-lg border border-border p-3 text-sm">
      <span className="text-muted-foreground">Signed in with the deployment's access code.</span>
      <Button
        variant="outline"
        size="sm"
        onClick={async () => {
          await api.logout();
          await client.invalidateQueries({ queryKey: ["session"] });
        }}
      >
        Sign out
      </Button>
    </div>
  );
}

/** Appearance (D-064): dark, light or the system setting, stored in this browser. */
function ThemeRow() {
  const { choice } = useTheme();
  const options: [ThemeChoice, string][] = [
    ["dark", "Dark"],
    ["light", "Light"],
    ["system", "System"],
  ];
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
      <span id="theme-label" className="text-sm font-medium">
        Appearance
      </span>
      <div role="radiogroup" aria-labelledby="theme-label" className="flex rounded-md border border-border p-0.5">
        {options.map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={choice === value}
            onClick={() => setTheme(value)}
            className={cn("h-7 rounded px-3 text-[13px]", choice === value ? "bg-surface-hover font-medium text-foreground" : "text-muted-foreground hover:text-foreground")}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}
