import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RotateCcw, Save } from "lucide-react";
import { toast } from "sonner";
import { AppShell, PageHeader } from "@/components/layout/AppHeader";
import { Banner } from "@/components/common/Feedback";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useSettings } from "@/hooks/useSettings";
import { api, ApiError } from "@/lib/api";
import { draftOf, valuesToSave, type Draft } from "@/lib/serverSettings";
import type { ServerSetting, ServerSettings } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Settings of the running service (D-072): stored on the server, no environment variable and no restart needed. */
export default function ServerSettingsPage() {
  const client = useQueryClient();
  const { settings: local } = useSettings();
  const query = useQuery({ queryKey: ["server-settings"], queryFn: api.serverSettings });
  const [draft, setDraft] = useState<Draft>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const fields = useMemo(() => query.data?.fields ?? [], [query.data]);
  const initial = useMemo(() => draftOf(fields), [fields]);
  useEffect(() => setDraft(initial), [initial]);

  const done = (data: ServerSettings, message: string) => {
    client.setQueryData(["server-settings"], data);
    void client.invalidateQueries({ queryKey: ["models"] });
    setErrors({});
    toast.success(message);
  };
  const fail = (error: unknown) => {
    if (error instanceof ApiError && Array.isArray(error.details)) {
      setErrors(Object.fromEntries((error.details as { key: string; message: string }[]).map((d) => [d.key, d.message])));
    }
    toast.error(error instanceof ApiError ? error.friendly : String(error));
  };
  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) => api.saveServerSettings(values, local.supervisor || undefined),
    onSuccess: (data) => done(data, "Settings saved – they apply to the next request"),
    onError: fail,
  });
  const reset = useMutation({ mutationFn: api.resetServerSettings, onSuccess: (data) => done(data, "All settings back to the start configuration"), onError: fail });

  const { values, invalid } = valuesToSave(fields, draft, initial);
  const changed = Object.keys(values).length;
  const groups = useMemo(() => [...new Set(fields.map((f) => f.group))], [fields]);
  const overridden = fields.filter((f) => f.overridden).length;

  return (
    <AppShell>
      <PageHeader
        title="Server settings"
        description="Settings of the running service. They are stored on the server, apply to every user from the next request on and need no environment variable or restart. API keys stay in the model settings of each browser."
        actions={
          <div className="flex gap-2">
            <Button variant="outline" size="sm" disabled={!overridden || reset.isPending} onClick={() => reset.mutate()}>
              <RotateCcw className="mr-1.5 h-3.5 w-3.5" /> Reset all
            </Button>
            <Button size="sm" disabled={!changed || invalid.length > 0 || save.isPending} onClick={() => save.mutate(values)}>
              <Save className="mr-1.5 h-3.5 w-3.5" /> Save{changed ? ` (${changed})` : ""}
            </Button>
          </div>
        }
      />
      <div className="mx-auto max-w-workspace space-y-8 px-6 py-6 lg:px-8">
        {query.error && (
          <Banner tone="error" title="The settings could not be loaded.">
            {query.error instanceof ApiError ? query.error.friendly : String(query.error)}
          </Banner>
        )}
        {query.isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
        {query.data?.updated_at && (
          <p className="text-xs text-muted-foreground">
            Last changed {new Date(query.data.updated_at).toLocaleString()}
            {query.data.updated_by ? ` by ${query.data.updated_by}` : ""} · {overridden} setting{overridden === 1 ? "" : "s"} differ from the start configuration
          </p>
        )}
        {groups.map((group) => (
          <section key={group} aria-label={group} className="space-y-3">
            <h2 className="text-sm font-medium">{group}</h2>
            <div className="divide-y divide-border rounded-lg border border-border">
              {fields
                .filter((f) => f.group === group)
                .map((f) => (
                  <SettingRow
                    key={f.key}
                    field={f}
                    value={draft[f.key]}
                    dirty={draft[f.key] !== initial[f.key]}
                    error={errors[f.key] ?? (invalid.includes(f.key) ? "not valid JSON" : undefined)}
                    onChange={(v) => setDraft((d) => ({ ...d, [f.key]: v }))}
                    onReset={() => save.mutate({ [f.key]: null })}
                  />
                ))}
            </div>
          </section>
        ))}
        {query.data && (
          <section aria-label="Environment only" className="space-y-2">
            <h2 className="text-sm font-medium">Set when the service starts</h2>
            <p className="text-xs text-muted-foreground">
              These stay environment variables: they say where the data lives, are secrets, point at server files or are security switches of the
              deployment.
            </p>
            <ul className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
              {query.data.environment_only.map((e) => (
                <li key={e.key} className="flex justify-between gap-3">
                  <code className="font-mono">{e.env}</code>
                  <span className="text-right text-muted-foreground">{e.reason}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </AppShell>
  );
}

function SettingRow({
  field,
  value,
  dirty,
  error,
  onChange,
  onReset,
}: {
  field: ServerSetting;
  value: string | boolean | undefined;
  dirty: boolean;
  error?: string;
  onChange: (v: string | boolean) => void;
  onReset: () => void;
}) {
  const id = `setting-${field.key}`;
  const start = field.start_value === null ? "empty" : typeof field.start_value === "object" ? JSON.stringify(field.start_value) : String(field.start_value);
  return (
    <div className={cn("grid gap-2 p-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,18rem)] sm:items-start", dirty && "bg-surface-hover/50")}>
      <div className="min-w-0 space-y-0.5">
        <label htmlFor={id} className="text-[13px] font-medium">
          {field.label}
          {field.overridden && <span className="ml-2 rounded bg-warn/15 px-1.5 py-0.5 text-[11px] font-normal text-warn">changed</span>}
        </label>
        {field.help && <p className="text-xs text-muted-foreground">{field.help}</p>}
        <p className="font-mono text-[11px] text-muted-foreground">
          {field.key} · start: {start}
          {field.overridden && (
            <button type="button" className="link ml-2" onClick={onReset}>
              reset
            </button>
          )}
        </p>
      </div>
      <div className="space-y-1">
        <SettingInput id={id} field={field} value={value} onChange={onChange} />
        {error && <p className="text-xs text-error">{error}</p>}
      </div>
    </div>
  );
}

function SettingInput({ id, field, value, onChange }: { id: string; field: ServerSetting; value: string | boolean | undefined; onChange: (v: string | boolean) => void }) {
  if (field.kind === "bool") return <Switch id={id} checked={value === true} onCheckedChange={(v) => onChange(v)} />;
  if (field.kind === "choice" && field.choices) {
    return (
      <Select value={String(value ?? "")} onValueChange={onChange}>
        <SelectTrigger id={id} className="font-mono text-xs">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {field.choices.map((c) => (
            <SelectItem key={String(c)} value={String(c)} className="font-mono text-xs">
              {String(c)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    );
  }
  if (field.kind === "json") {
    return <Textarea id={id} rows={2} className="glass-input font-mono text-xs" value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} placeholder="{}" />;
  }
  return (
    <Input
      id={id}
      className="glass-input font-mono text-xs"
      inputMode={field.kind === "int" || field.kind === "float" ? "decimal" : undefined}
      value={String(value ?? "")}
      placeholder={field.nullable ? "empty = default" : undefined}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}
