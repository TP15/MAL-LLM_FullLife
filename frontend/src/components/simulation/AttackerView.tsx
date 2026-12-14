import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { EmptyState, SectionTitle } from "@/components/common/Feedback";
import { InstanceGraph } from "@/components/instance/InstanceGraph";
import { AssetSteps } from "@/components/language/AssetSteps";
import { api } from "@/lib/api";
import { splitInstanceStep } from "@/lib/elements";
import { formatNumber } from "@/lib/format";
import type { MalModel } from "@/lib/language";
import { ALL_ATTACKERS as ALL, attackerState } from "@/lib/attackers";
import type { InstanceSpec, RawResults, TraceStep } from "@/lib/types";
import { cn } from "@/lib/utils";

const assetOf = (step: string) => splitInstanceStep(step).asset;

/**
 * Where the attackers are (D-064): one Monte Carlo iteration replayed with its own seed, played over
 * time on the instance graph. Each attacker is propagated from its own entry points; "All attackers"
 * is the engine's combined run of that iteration. A visualisation only: the metrics above come from
 * all iterations, this view adds no numbers to them.
 */
export function AttackerView({
  runId,
  spec,
  language,
  variants,
  raw,
}: {
  runId: string;
  spec: InstanceSpec;
  language: MalModel | null;
  variants: string[];
  raw: RawResults | null;
}) {
  const [variant, setVariant] = useState(variants[0] ?? "baseline");
  const [iteration, setIteration] = useState(0);
  const [attacker, setAttacker] = useState(ALL);
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);

  const trace = useQuery({
    queryKey: ["trace", runId, variant, iteration],
    queryFn: () => api.simulationTrace(runId, variant, iteration),
    retry: false,
  });
  const data = trace.data;

  // iterations of this variant in which any target was compromised (from the stored raw results)
  const successful = useMemo(() => {
    const rows = raw?.variants[variant] ?? [];
    return rows.flatMap((row, i) => (Object.values(row).some((v) => v !== null && v !== undefined) ? [i] : []));
  }, [raw, variant]);

  const steps: TraceStep[] = useMemo(() => {
    if (!data) return [];
    if (attacker === ALL) return data.combined.steps;
    return data.attackers.find((a) => a.name === attacker)?.steps ?? [];
  }, [data, attacker]);
  const end = useMemo(() => (steps.length ? Math.max(...steps.map((s) => s.time)) : (data?.horizon ?? 0)), [steps, data]);
  const times = useMemo(() => [...new Set(steps.map((s) => s.time))].sort((a, b) => a - b), [steps]);

  // a new iteration or attacker starts at the end, so the whole spread is visible first
  useEffect(() => {
    setPlaying(false);
    setT(end);
  }, [end, variant, iteration, attacker]);

  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => {
      setT((prev) => {
        const next = prev + Math.max(end / 120, 0.01);
        if (next >= end) {
          setPlaying(false);
          return end;
        }
        return next;
      });
    }, 60);
    return () => window.clearInterval(id);
  }, [playing, end]);

  const view = useMemo(() => (data ? attackerState(data, attacker, t) : null), [data, attacker, t]);

  if (trace.error) return <EmptyState>The iteration could not be replayed: {(trace.error as Error).message}</EmptyState>;

  const max = Math.max((data?.iterations ?? 1) - 1, 0);
  const prevOk = [...successful].reverse().find((i) => i < iteration);
  const nextOk = successful.find((i) => i > iteration);
  const play = () => {
    if (t >= end) setT(0);
    setPlaying((p) => !p);
  };
  const jump = (dir: 1 | -1) => {
    setPlaying(false);
    const eps = 1e-9;
    const target = dir === 1 ? times.find((x) => x > t + eps) : [...times].reverse().find((x) => x < t - eps);
    setT(target ?? (dir === 1 ? end : 0));
  };
  const selectedAsset = spec.assets.find((a) => a.id === selected) ?? null;

  return (
    <section className="space-y-3" aria-labelledby="attackers-title">
      <SectionTitle>
        <span id="attackers-title">Where the attackers are</span>
      </SectionTitle>
      <p className="max-w-3xl text-[13px] text-muted-foreground">
        Replays one iteration of the simulation with its own seed and plays it over time. Each attacker starts from its own entry points; “All attackers” is the run the
        engine counted. The metrics above come from all {data ? data.iterations.toLocaleString() : ""} iterations; this view adds no numbers to them.
      </p>

      <div className="flex flex-wrap items-end gap-x-4 gap-y-2 rounded-lg border border-border bg-card p-3 text-[13px]">
        <label className="space-y-1">
          <span className="label-quiet block">Variant</span>
          <Select value={variant} onValueChange={setVariant}>
            <SelectTrigger className="h-8 w-44" aria-label="Trace variant">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {variants.map((v) => (
                <SelectItem key={v} value={v}>
                  {v}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </label>
        <div className="space-y-1">
          <label htmlFor="trace-iteration" className="label-quiet block">
            Iteration (0–{max})
          </label>
          <div className="flex items-center gap-1">
            <Button size="icon" variant="outline" className="h-8 w-8" disabled={prevOk === undefined} onClick={() => setIteration(prevOk!)} aria-label="Previous iteration that reaches a target">
              <ChevronLeft className="h-4 w-4" />
            </Button>
            <Input
              id="trace-iteration"
              type="number"
              min={0}
              max={max}
              className="h-8 w-24 font-mono"
              value={iteration}
              onChange={(e) => {
                const n = Number(e.target.value);
                if (Number.isInteger(n) && n >= 0 && n <= max) setIteration(n);
              }}
            />
            <Button size="icon" variant="outline" className="h-8 w-8" disabled={nextOk === undefined} onClick={() => setIteration(nextOk!)} aria-label="Next iteration that reaches a target">
              <ChevronRight className="h-4 w-4" />
            </Button>
          </div>
        </div>
        <div className="space-y-1">
          <span className="label-quiet block">Attacker</span>
          <div role="radiogroup" aria-label="Attacker" className="flex flex-wrap gap-1">
            {[ALL, ...(data?.attackers.map((a) => a.name) ?? [])].map((name) => (
              <button
                key={name}
                type="button"
                role="radio"
                aria-checked={attacker === name}
                onClick={() => setAttacker(name)}
                className={cn(
                  "h-8 rounded-md border px-2.5 text-[13px]",
                  attacker === name ? "border-foreground/40 bg-surface-hover font-medium" : "border-border text-muted-foreground hover:text-foreground",
                )}
              >
                {name === ALL ? "All attackers" : name}
              </button>
            ))}
          </div>
        </div>
        <p className="ml-auto text-xs text-muted-foreground">
          {successful.length ? `${successful.length.toLocaleString()} of ${(data?.iterations ?? 0).toLocaleString()} iterations reach a target` : null}
        </p>
      </div>

      {!data || !view ? (
        <p className="text-sm text-muted-foreground">Replaying the iteration…</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-card px-3 py-2">
            <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => jump(-1)} aria-label="Previous event">
              <SkipBack className="h-4 w-4" />
            </Button>
            <Button size="icon" variant="outline" className="h-8 w-8" onClick={play} aria-label={playing ? "Pause" : "Play"}>
              {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
            </Button>
            <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => jump(1)} aria-label="Next event">
              <SkipForward className="h-4 w-4" />
            </Button>
            <input
              type="range"
              min={0}
              max={end || 1}
              step={(end || 1) / 500}
              value={t}
              onChange={(e) => {
                setPlaying(false);
                setT(Number(e.target.value));
              }}
              className="mx-2 min-w-[12rem] flex-1 accent-[hsl(var(--primary))]"
              aria-label="Time"
              aria-valuetext={`time ${formatNumber(t, 2)} of ${formatNumber(end, 2)}`}
            />
            <span className="w-40 text-right font-mono text-xs tabular-nums" aria-live="off">
              t = {formatNumber(t, 2)} / {formatNumber(end, 2)}
            </span>
          </div>

          <div className="grid gap-4 2xl:grid-cols-[minmax(0,1fr)_22rem]">
            <div className="space-y-2">
              <InstanceGraph
                spec={spec}
                states={view.states}
                moves={view.moves}
                selected={selected}
                onSelect={setSelected}
                height={460}
                label={`Attacker positions at time ${formatNumber(t, 2)}`}
              />
              <Legend />
              <p className="text-[13px]" aria-live="polite">
                {view.reachedSteps} attack steps reached on {view.reachedAssets} assets.{" "}
                {view.targetsReached.length ? (
                  <span className="text-error">Target reached: {view.targetsReached.map((s) => `${s.step} at t = ${formatNumber(s.time, 2)}`).join(", ")}.</span>
                ) : (
                  <span className="text-muted-foreground">No target reached yet.</span>
                )}
              </p>
            </div>
            <div className="space-y-3">
              {selectedAsset && (
                <aside className="space-y-2 rounded-lg border border-border bg-card p-3" aria-label="Asset details">
                  <h4 className="font-mono text-[13px] font-semibold">inst:{selectedAsset.id}</h4>
                  <AssetSteps model={language} type={selectedAsset.type} highlight={view.stepsOn(selectedAsset.id)} />
                </aside>
              )}
              <Timeline steps={steps} t={t} onSeek={(x) => (setPlaying(false), setT(x))} filter={selected} />
            </div>
          </div>
        </>
      )}
    </section>
  );
}

function Legend() {
  const items: [string, string][] = [
    ["border-2 border-dashed border-error", "entry point"],
    ["border border-error bg-error/20", "reached"],
    ["border-2 border-error bg-error", "attacker is here (latest step)"],
    ["border-2 border-foreground/70", "target (octagon)"],
    ["border-[3px] border-error bg-error/20", "target reached"],
  ];
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground" aria-label="Legend">
      {items.map(([cls, label]) => (
        <li key={label} className="flex items-center gap-1.5">
          <span className={cn("inline-block h-3 w-4 rounded-sm", cls)} aria-hidden />
          {label}
        </li>
      ))}
      <li className="flex items-center gap-1.5">
        <span className="inline-block h-0.5 w-4 bg-error" aria-hidden />
        move between assets
      </li>
    </ul>
  );
}

function Timeline({ steps, t, onSeek, filter }: { steps: TraceStep[]; t: number; onSeek: (t: number) => void; filter: string | null }) {
  const shown = filter ? steps.filter((s) => assetOf(s.step) === filter || (s.via && assetOf(s.via) === filter)) : steps;
  return (
    <section className="rounded-lg border border-border bg-card" aria-label="Attack steps in time order">
      <header className="flex items-center justify-between border-b border-border px-3 py-2">
        <h4 className="text-[13px] font-semibold">Steps in time order</h4>
        <span className="text-xs text-muted-foreground">{filter ? `on or from ${filter}` : `${steps.length} steps`}</span>
      </header>
      <ol className="max-h-[26rem] overflow-y-auto py-1 text-xs">
        {shown.map((s, i) => {
          const done = s.time <= t + 1e-9;
          return (
            <li key={`${s.step}-${i}`}>
              <button
                type="button"
                onClick={() => onSeek(s.time)}
                className={cn("grid w-full grid-cols-[3.5rem_1fr] gap-2 px-3 py-1 text-left hover:bg-surface-hover", !done && "text-muted-foreground/60")}
              >
                <span className="font-mono tabular-nums">{formatNumber(s.time, 2)}</span>
                <span className="min-w-0">
                  <span className={cn("block truncate font-mono", done && "text-foreground")}>{s.step.replace(/^inst:/, "")}</span>
                  {s.via && <span className="block truncate text-muted-foreground">from {s.via.replace(/^inst:/, "")}</span>}
                </span>
              </button>
            </li>
          );
        })}
        {!shown.length && <li className="px-3 py-2 text-muted-foreground">No steps.</li>}
      </ol>
    </section>
  );
}
