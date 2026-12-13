import { useEffect, useState } from "react";
import { Save } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { ElementChip } from "@/components/common/Chips";
import { SectionTitle } from "@/components/common/Feedback";
import { notifyError } from "@/hooks/useAction";
import { useRefreshRun } from "@/hooks/useRun";
import { useSettings } from "@/hooks/useSettings";
import { api } from "@/lib/api";
import type { LCO, SimulationConfig } from "@/lib/types";

/** Simulation config as a form (UI spec §6.3). Iterations, seed, horizon and variant defense
 *  toggles are editable; saving creates a human-directed version that is validated again. */
export function ConfigForm({ lco, json, isLatest }: { lco: LCO; json: string; isLatest: boolean }) {
  const [config, setConfig] = useState<SimulationConfig | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const { settings } = useSettings();
  const refresh = useRefreshRun(lco.run_id);
  const editable = isLatest && lco.stage_status.simulation !== "approved";

  const discard = () => {
    try {
      setConfig(JSON.parse(json) as SimulationConfig);
      setDirty(false);
    } catch {
      setConfig(null);
    }
  };
  useEffect(discard, [json]);

  if (!config) return <p className="text-sm text-muted-foreground">The configuration is not valid JSON; use the JSON view.</p>;
  const mc = config.monte_carlo;
  const change = (next: SimulationConfig) => {
    setConfig(next);
    setDirty(true);
  };

  const save = async () => {
    setBusy(true);
    try {
      const result = await api.edit(lco.run_id, "simulation", config, null, settings.supervisor || "supervisor");
      result.passed ? toast.success("Configuration saved and validated") : toast.error("Saved, but validation failed");
      await refresh();
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5 text-sm">
      {!editable && <p className="text-xs text-muted-foreground">{isLatest ? "The configuration is approved; reopen gate 3 to change it." : "Older version – read only."}</p>}
      <section className="space-y-2">
        <SectionTitle>Scenario: {config.scenario_name}</SectionTitle>
        {config.attackers.map((a) => (
          <div key={a.name} className="flex flex-wrap items-center gap-1">
            <span className="text-muted-foreground">Attacker {a.name}, entry points:</span>
            {a.entry_points.map((e) => (
              <ElementChip key={`${e.asset_id}.${e.attack_step}`} name={`inst:${e.asset_id}.${e.attack_step}`} />
            ))}
          </div>
        ))}
        <div className="flex flex-wrap items-center gap-1">
          <span className="text-muted-foreground">Targets:</span>
          {config.targets.map((t) => (
            <ElementChip key={`${t.asset_id}.${t.attack_step}`} name={`inst:${t.asset_id}.${t.attack_step}`} />
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <span className="text-muted-foreground">Baseline defense states:</span>
          {config.defense_states.length ? config.defense_states.map((d) => <code key={`${d.asset_id}.${d.defense}`} className="text-xs">{`${d.asset_id}.${d.defense}=${d.enabled ? "on" : "off"}`}</code>) : <span>as in the instance model</span>}
        </div>
        {config.ttc_overrides.length > 0 && (
          <ul className="list-disc pl-5 text-xs">
            {config.ttc_overrides.map((o, i) => (
              <li key={i}>
                TTC of {o.asset_id ?? o.asset_type}.{o.attack_step}: {o.distribution.distribution}({o.distribution.parameters.join(", ")})
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="space-y-2">
        <SectionTitle>Monte Carlo</SectionTitle>
        <div className="grid gap-3 sm:grid-cols-3">
          {(["iterations", "seed", "time_horizon"] as const).map((key) => (
            <label key={key} className="space-y-1">
              <span className="text-xs text-muted-foreground">{key.replace("_", " ")}</span>
              <Input
                type="number"
                value={mc[key]}
                disabled={!editable}
                min={key === "seed" ? undefined : 1}
                onChange={(e) => change({ ...config, monte_carlo: { ...mc, [key]: Number(e.target.value) } })}
                className="glass-input"
              />
            </label>
          ))}
        </div>
      </section>

      <section className="space-y-2">
        <SectionTitle>Variants</SectionTitle>
        {config.variants.map((v, vi) => (
          <div key={v.name} className="glass-card space-y-2 p-3">
            <p>
              <span className="font-mono">{v.name}</span> <span className="text-muted-foreground">— {v.description}</span>
            </p>
            <ul className="space-y-1">
              {v.defense_states.map((d, di) => (
                <li key={`${d.asset_id}.${d.defense}`} className="flex items-center gap-2">
                  <Switch
                    checked={d.enabled}
                    disabled={!editable}
                    aria-label={`${v.name}: ${d.asset_id}.${d.defense}`}
                    onCheckedChange={(on) =>
                      change({
                        ...config,
                        variants: config.variants.map((x, i) => (i !== vi ? x : { ...x, defense_states: x.defense_states.map((y, j) => (j === di ? { ...y, enabled: on } : y)) })),
                      })
                    }
                  />
                  <code className="text-xs">
                    {d.asset_id}.{d.defense}
                  </code>
                  <span className="text-xs text-muted-foreground">{d.enabled ? "on" : "off"}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </section>
      {editable && (
        <div className="flex justify-end gap-2">
          <Button onClick={save} disabled={!dirty || busy}>
            <Save className="mr-1 h-4 w-4" /> {busy ? "Saving…" : "Save as new version"}
          </Button>
          <Button variant="ghost" onClick={discard} disabled={!dirty || busy}>
            Discard changes
          </Button>
        </div>
      )}
    </div>
  );
}
