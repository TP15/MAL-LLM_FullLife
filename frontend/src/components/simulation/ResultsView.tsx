import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { BadgeCheck, Download, FileText, Play, ShieldX } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { DecisionChip, ElementChip } from "@/components/common/Chips";
import { Banner, EmptyState, ProgressState, SectionTitle } from "@/components/common/Feedback";
import { Markdown } from "@/components/common/Markdown";
import { InstanceGraph } from "@/components/instance/InstanceGraph";
import { useInstance, useLanguage } from "@/components/instance/InstanceViews";
import { AttackerView } from "@/components/simulation/AttackerView";
import { useAction } from "@/hooks/useAction";
import { useArtifactContent, useRefreshRun } from "@/hooks/useRun";
import { useSettings } from "@/hooks/useSettings";
import { api } from "@/lib/api";
import { cdf } from "@/lib/cdf";
import { splitInstanceStep } from "@/lib/elements";
import { downloadText, formatNumber, formatSigned } from "@/lib/format";
import type { LCO, RawResults } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useTheme } from "@/lib/theme";

/** Chart colours from the theme tokens (D-064): the chosen variant solid, the comparison muted and dashed. */
function chartColors() {
  const css = (name: string, alpha = 1) => {
    const v = getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
    return v ? `hsla(${v.split(/\s+/).join(", ")}, ${alpha})` : "#888";
  };
  return { main: css("primary"), other: css("muted-foreground"), grid: css("border"), axis: css("muted-foreground"), text: css("foreground"), card: css("popover") };
}

/** Results and report (UI spec §6.4). All numbers come from the engine's metrics. */
export function ResultsView({ lco }: { lco: LCO }) {
  const refresh = useRefreshRun(lco.run_id);
  const { ready, setOpen } = useSettings();
  const { run, running, elapsed, cancel } = useAction();
  // Study E5 (D-054): `?links=off` shows only the numbers: no explanations, no linked decisions.
  const [params, setParams] = useSearchParams();
  const links = params.get("links") !== "off";
  const setLinks = (on: boolean) =>
    setParams(
      (p) => {
        const next = new URLSearchParams(p);
        if (on) next.delete("links");
        else next.set("links", "off");
        return next;
      },
      { replace: true },
    );
  const status = useQuery({ queryKey: ["simstatus", lco.run_id, lco.artifacts.length], queryFn: () => api.simulationStatus(lco.run_id) });
  const done = status.data?.state === "done";
  const metricsQuery = useQuery({ queryKey: ["metrics", lco.run_id, status.data?.metrics?.artifact_id], queryFn: () => api.metrics(lco.run_id), enabled: done });
  const raw = useArtifactContent(lco.run_id, status.data?.sim_results?.artifact_id);
  const report = useQuery({
    queryKey: ["report", lco.run_id, status.data?.report?.artifact_id, links],
    queryFn: () => api.report(lco.run_id, links),
    enabled: Boolean(status.data?.report?.validation?.passed),
    retry: false,
  });
  const instance = useInstance(lco);
  const language = useLanguage(lco);
  const { theme } = useTheme();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const colors = useMemo(chartColors, [theme]);
  const [variant, setVariant] = useState("baseline");
  const [compare, setCompare] = useState<string>("none");
  const [path, setPath] = useState<string[] | undefined>();

  const metrics = metricsQuery.data?.metrics;
  const findings = metricsQuery.data?.findings ?? {};
  const variants = metrics ? Object.keys(metrics.variants) : [];
  const targets = metrics ? Object.keys(metrics.variants[variants[0]] ?? {}) : [];
  const [target, setTarget] = useState<string | null>(null);
  const activeTarget = target ?? targets[0];
  const rawResults = useMemo<RawResults | null>(() => {
    try {
      return raw.data ? (JSON.parse(raw.data) as RawResults) : null;
    } catch {
      return null;
    }
  }, [raw.data]);
  const curve = useMemo(() => (rawResults && activeTarget && metrics ? cdf(rawResults, activeTarget, metrics.horizon) : []), [rawResults, activeTarget, metrics]);

  const simulate = async () => {
    const result = await run("Running the simulation", (signal) => api.runSimulation(lco.run_id, signal));
    if (result) toast.success("Simulation finished");
    await refresh();
  };
  const writeReport = async () => {
    const result = await run("Writing the analyst report", (signal) => api.writeReport(lco.run_id, signal));
    if (result) result.passed ? toast.success("Report validated") : toast.error("The report did not pass validation", { description: result.diagnostics.map((d) => d.message).join("; ") });
    await refresh();
  };

  if (lco.stage_status.simulation !== "approved") {
    return (
      <Banner tone="info" title="Gate 3 approves the simulation configuration first.">
        <Link className="link" to={`/runs/${lco.run_id}/simulation?tab=gate`}>
          Go to gate 3
        </Link>
      </Banner>
    );
  }

  const shown = [variant, ...(compare !== "none" && compare !== variant ? [compare] : [])];
  const reportArtifact = status.data?.report;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="mr-auto text-[15px] font-semibold">Results and report</h3>
        <Button onClick={simulate} disabled={Boolean(running)}>
          <Play className="mr-1 h-4 w-4" /> {done ? "Run again" : "Run simulation"}
        </Button>
        <Button variant="outline" onClick={writeReport} disabled={!done || Boolean(running) || !ready} title={!ready ? "Configure API settings first…" : undefined}>
          <FileText className="mr-1 h-4 w-4" /> {reportArtifact ? "Rewrite report" : "Write report"}
        </Button>
        <Button variant="outline" asChild>
          <Link to={`/runs/${lco.run_id}/simulation?tab=gate`}>
            <ShieldX className="mr-1 h-4 w-4" /> Override at gate 3
          </Link>
        </Button>
      </div>
      {!ready && (
        <p className="text-xs text-warn">
          The report is written by the LLM. <button type="button" className="underline" onClick={() => setOpen(true)}>Configure API settings first…</button>
        </p>
      )}
      {running && <ProgressState label={running} elapsed={elapsed} onCancel={cancel} />}

      {!done ? (
        <EmptyState>Run the simulation to see the results. It uses the approved configuration and fixed seeds (common random numbers across variants).</EmptyState>
      ) : !metrics ? (
        <p className="text-sm text-muted-foreground">Loading metrics…</p>
      ) : (
        <>
          <section className="space-y-3 rounded-lg border border-border bg-card p-4">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-muted-foreground">variant</span>
              <VariantSelect value={variant} onChange={setVariant} variants={variants} />
              <span className="text-muted-foreground">compare with</span>
              <VariantSelect value={compare} onChange={setCompare} variants={["none", ...variants]} />
              <span className="ml-auto text-xs text-muted-foreground">
                engine {metrics.engine} · horizon {metrics.horizon}
              </span>
            </div>
            <MetricsTable metrics={metrics} targets={targets} variant={variant} compare={compare === "none" ? null : compare} onSelect={setTarget} selected={activeTarget} />
          </section>

          <div className="grid gap-4 xl:grid-cols-2">
            <section className="space-y-2 rounded-lg border border-border bg-card p-4">
              <SectionTitle>
                Time to compromise (CDF) – <ElementChip name={activeTarget} />
              </SectionTitle>
              {curve.length ? (
                <div className="h-72" role="img" aria-label={`Cumulative probability of compromise over time for ${shown.join(" and ")}`}>
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={curve} margin={{ top: 8, right: 64, left: 0, bottom: 8 }}>
                      <CartesianGrid stroke={colors.grid} vertical={false} />
                      <XAxis dataKey="t" stroke={colors.axis} fontSize={11} label={{ value: "time", position: "insideBottomRight", offset: -4, fill: colors.axis, fontSize: 11 }} />
                      <YAxis domain={[0, 1]} stroke={colors.axis} fontSize={11} />
                      <Tooltip contentStyle={{ background: colors.card, border: `1px solid ${colors.grid}`, borderRadius: 6, fontSize: 12 }} formatter={(v: number) => v.toFixed(3)} />
                      <Legend />
                      {shown.map((v, i) => (
                        <Line
                          key={v}
                          type="stepAfter"
                          dataKey={v}
                          stroke={i === 0 ? colors.main : colors.other}
                          strokeDasharray={i === 0 ? undefined : "5 4"}
                          dot={false}
                          strokeWidth={2}
                          isAnimationActive={false}
                          label={(props: { index?: number; x?: number; y?: number }) =>
                            props.index === curve.length - 1 ? (
                              <text x={(props.x ?? 0) + 4} y={props.y} fill={colors.text} fontSize={11} dominantBaseline="middle">
                                {v}
                              </text>
                            ) : (
                              <g />
                            )
                          }
                        />
                      ))}
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState>Raw iteration results are not available.</EmptyState>
              )}
            </section>
            <section className="space-y-2 rounded-lg border border-border bg-card p-4">
              <SectionTitle>Top attack paths ({variant})</SectionTitle>
              <ol className="space-y-2 text-sm">
                {(findings[activeTarget]?.paths ?? [])
                  .filter((p) => p.variant === variant)
                  .map((p, i) => {
                    const assets = [...new Set(p.path.map((s) => splitInstanceStep(s).asset))];
                    const active = path && path.join() === assets.join();
                    return (
                      <li key={i} className={cn("rounded-md border p-2", active ? "border-error/60" : "border-border")}>
                        <button type="button" className="w-full text-left" onClick={() => setPath(active ? undefined : assets)} aria-pressed={Boolean(active)}>
                          <span className="font-medium">{i + 1}.</span> <span className="text-muted-foreground">({formatNumber(p.frequency * 100, 1)} % of successful iterations)</span>
                          <span className="mt-1 block font-mono text-xs">{p.path.join(" → ")}</span>
                        </button>
                        {links && (
                          <span className="mt-1 flex flex-wrap items-center gap-1">
                            <span className="text-xs text-muted-foreground">decisions:</span>
                            {p.decisions.length ? p.decisions.map((d) => <DecisionChip key={d} id={d} />) : <span className="text-xs">–</span>}
                          </span>
                        )}
                      </li>
                    );
                  })}
              </ol>
              <p className="text-xs text-muted-foreground">Click a path to highlight it in the instance graph.</p>
            </section>
          </div>

          {instance.data && (
            <section className="space-y-2">
              <SectionTitle>Instance graph {path ? "(path highlighted)" : ""}</SectionTitle>
              <InstanceGraph spec={instance.data.instance} path={path} height={380} label="Instance graph with the selected attack path" />
            </section>
          )}

          {instance.data && <AttackerView runId={lco.run_id} spec={instance.data.instance} language={language} variants={variants} raw={rawResults} />}
        </>
      )}

      <section className="space-y-2">
        <SectionTitle
          actions={
            <div className="flex items-center gap-3">
              <label className="flex cursor-pointer items-center gap-1.5 text-xs text-muted-foreground" title="Shows only the metrics table and the attack paths, without the copilot's explanations and without linked decisions (user study E5).">
                <input type="checkbox" checked={!links} onChange={(e) => setLinks(!e.target.checked)} />
                Numbers only
              </label>
              {report.data && (
                <Button variant="outline" size="sm" onClick={() => downloadText(`report-${lco.run_id.slice(0, 8)}.md`, report.data!, "text/markdown")}>
                  <Download className="mr-1 h-3.5 w-3.5" /> .md
                </Button>
              )}
            </div>
          }
        >
          Analyst report
        </SectionTitle>
        {reportArtifact?.validation && (
          <p className={cn("flex items-center gap-1 text-xs", reportArtifact.validation.passed ? "text-ok" : "text-error")}>
            <BadgeCheck className="h-4 w-4" aria-hidden />
            {reportArtifact.validation.passed
              ? links
                ? "Report validation passed: every number comes from the metrics and every cited decision is active."
                : "Report validation passed. Numbers only: explanations and linked decisions are hidden."
              : `Report validation failed (${reportArtifact.validation.diagnostics.length} diagnostics).`}
          </p>
        )}
        {report.data ? (
          <div className="rounded-lg border border-border bg-card p-5">
            <Markdown>{report.data}</Markdown>
          </div>
        ) : (
          <EmptyState>The report appears here after “Write report”.</EmptyState>
        )}
      </section>
    </div>
  );
}

function VariantSelect({ value, onChange, variants }: { value: string; onChange: (v: string) => void; variants: string[] }) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className="h-8 w-48">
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
  );
}

function MetricsTable({ metrics, targets, variant, compare, onSelect, selected }: { metrics: import("@/lib/types").Metrics; targets: string[]; variant: string; compare: string | null; onSelect: (t: string) => void; selected: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-muted-foreground">
          <tr>
            <th className="py-1 pr-3">Target</th>
            <th className="py-1 pr-3 text-right">P(success)</th>
            <th className="py-1 pr-3 text-right">TTC median</th>
            <th className="py-1 pr-3 text-right">p10–p90</th>
            <th className="py-1 pr-3 text-right">Δ vs {compare ?? "baseline"}</th>
          </tr>
        </thead>
        <tbody>
          {targets.map((t) => {
            const m = metrics.variants[variant]?.[t];
            const base = metrics.variants[compare ?? "baseline"]?.[t];
            if (!m) return null;
            const dp = base && base !== m ? m.p_success - base.p_success : m.delta_p_success;
            const dt = base && base !== m && m.ttc_median !== undefined && base.ttc_median !== undefined ? m.ttc_median - base.ttc_median : undefined;
            return (
              <tr key={t} className={cn("border-t border-border cursor-pointer hover:bg-surface-hover", t === selected && "bg-primary/5")} onClick={() => onSelect(t)}>
                <td className="py-1.5 pr-3">
                  <ElementChip name={t} />
                </td>
                <td className="py-1.5 pr-3 text-right font-mono">{formatNumber(m.p_success)}</td>
                <td className="py-1.5 pr-3 text-right font-mono">{formatNumber(m.ttc_median, 2)}</td>
                <td className="py-1.5 pr-3 text-right font-mono">
                  {formatNumber(m.ttc_p10, 2)}–{formatNumber(m.ttc_p90, 2)}
                </td>
                <td className="py-1.5 pr-3 text-right font-mono">
                  {dp === undefined ? "–" : formatSigned(dp)}
                  {dt !== undefined && ` / ${formatSigned(dt, 2)}`}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
