import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Play } from "lucide-react";
import { toast } from "sonner";
import { ProgressExplain } from "@/components/eval/Explain";
import { Banner } from "@/components/common/Feedback";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { notifyError } from "@/hooks/useAction";
import { useSettings } from "@/hooks/useSettings";
import { evalApi, evalKeyHeaders } from "@/lib/api";
import { formatElapsed, formatNumber } from "@/lib/format";
import { SELECT } from "@/components/eval/shared";

// ---- progress ----------------------------------------------------------------------------------------

const UNIT_DONE = new Set(["done", "failed_validation", "error", "not_run_budget", "cancelled"]);
const STATUS_TONE: Record<string, "info" | "warn" | "error"> = { paused: "warn", interrupted: "warn", cancelled: "warn" };
const LEVEL_CLASS: Record<string, string> = { info: "text-muted-foreground", warning: "text-amber-500", error: "text-destructive" };

/** Re-renders every second while ``active`` (elapsed times and "last activity" stay current). */
function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  return now;
}

function since(iso: string | null | undefined, now: number): string {
  return iso ? formatElapsed(Math.max(0, now - new Date(iso).getTime())) : "–";
}

export function ProgressTab({ id, unitFilter, setUnitFilter }: { id: string; unitFilter: string; setUnitFilter: (unit: string) => void }) {
  const { settings } = useSettings();
  const qc = useQueryClient();
  const [caseFilter, setCaseFilter] = useState("");
  const status = useQuery({
    queryKey: ["eval", "status", id],
    queryFn: () => evalApi.status(id),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 2000 : false),
  });
  const s = status.data;
  const running = s?.status === "running";
  const now = useNow(running);
  if (!s) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const allUnits = s.unit_list ?? [];
  const caseIds = [...new Set(allUnits.map((u) => u.case_id).filter(Boolean))];
  const units = caseFilter ? allUnits.filter((u) => u.case_id === caseFilter) : allUnits;
  const relevant = units.filter((u) => u.pilot === !!s.last_start_pilot && !u.unit_id.startsWith("fixed:"));
  const finished = relevant.filter((u) => UNIT_DONE.has(u.status)).length;
  const active = units.filter((u) => u.status === "running");
  const shown = new Set(units.map((u) => u.unit_id));
  const log = [...(s.log ?? [])]
    .reverse()
    .filter((e) => (unitFilter ? e.unit_id === unitFilter : !caseFilter || !e.unit_id || shown.has(e.unit_id)));
  const resume = async () => {
    try {
      await evalApi.start(id, !!s.last_start_pilot, null, evalKeyHeaders(settings.providers));
      toast.success("Resumed");
      await qc.invalidateQueries({ queryKey: ["eval"] });
    } catch (e) {
      notifyError(e);
    }
  };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-border p-3 text-sm">
        <Badge variant={running ? "default" : "outline"} className="capitalize">{s.status}</Badge>
        {s.phase && <span>phase: <strong>{s.phase}</strong></span>}
        <span>{s.last_start_pilot ? "pilot units" : "units"}: <strong>{finished} of {relevant.length}</strong> finished</span>
        <span className="text-muted-foreground">last activity {since(s.heartbeat_at, now)} ago</span>
        {running && <span className="text-muted-foreground">worker {s.worker_alive ? "alive in this server" : "in another process"}</span>}
        <div className="ml-auto h-2 w-48 overflow-hidden rounded bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={relevant.length} aria-valuenow={finished}>
          <div className="h-full bg-primary transition-all" style={{ width: `${relevant.length ? (100 * finished) / relevant.length : 0}%` }} />
        </div>
      </div>
      {s.message && s.status !== "running" && (
        <Banner tone={STATUS_TONE[s.status] ?? "info"} title={s.message.startsWith(s.status) ? s.message : `${s.status}: ${s.message}`}>
          {(s.status === "interrupted" || s.status === "paused") && (
            <Button size="sm" className="mt-2" onClick={resume}><Play className="mr-1 h-4 w-4" /> Resume {s.last_start_pilot ? "pilot" : ""}</Button>
          )}
        </Banner>
      )}
      {active.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Now running</h3>
          {active.map((u) => (
            <div key={u.unit_id} className="rounded-lg border border-primary/40 bg-primary/5 p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs">{u.unit_id}</span>
                <span className="text-muted-foreground">for {since(u.started_at, now)}</span>
                {u.run_id && <Link className="text-primary underline" to={`/runs/${u.run_id}/dsl`}>open run</Link>}
              </div>
              <p className="mt-1">{u.step ?? "starting…"}</p>
            </div>
          ))}
        </div>
      )}
      <div className="flex flex-wrap gap-2 text-sm">
        {Object.entries({ ...s.units }).map(([k, v]) => <Badge key={k} variant="outline">{k}: {v}</Badge>)}
        {Object.entries(s.pilot_units).map(([k, v]) => <Badge key={`p-${k}`} variant="outline">pilot {k}: {v}</Badge>)}
      </div>
      <p className="text-sm">
        Tokens {formatNumber(s.tokens_used)} (generators) + {formatNumber(s.judge_tokens_used)} (judges)
        {s.budget.tokens ? ` of ${formatNumber(s.budget.tokens)} budget` : ""} · cost {s.cost_used === null ? "unknown" : s.cost_used.toFixed(2)}
        {s.budget.currency ? ` of ${s.budget.currency}` : ""}
      </p>
      {!!s.failures?.length && (
        <Banner tone="error" title={`${s.failures.length} failed units`}>
          <ul className="list-disc pl-4">{s.failures.slice(0, 10).map((f) => <li key={f.unit_id}><span className="font-mono">{f.unit_id}</span>: {f.reason}</li>)}</ul>
        </Banner>
      )}
      <ProgressExplain />
      {caseIds.length > 1 && (
        <div className="flex items-center gap-2 text-sm">
          <Label htmlFor="eval-case">Case</Label>
          <select id="eval-case" className={SELECT} value={caseFilter} onChange={(e) => { setCaseFilter(e.target.value); setUnitFilter(""); }}>
            <option value="">all cases</option>
            {caseIds.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
      )}
      <div className="space-y-4">
        <div className="max-h-[40vh] overflow-auto rounded-lg border border-border">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-background"><tr className="border-b border-border text-left text-muted-foreground"><th className="p-2">Unit</th><th className="p-2">Status</th><th className="p-2">Duration</th><th className="p-2">Outcome</th><th className="p-2">Tokens</th><th className="p-2">Run</th></tr></thead>
            <tbody>
              {units.map((u) => (
                <tr key={u.unit_id} className={`border-b border-border/50 ${unitFilter === u.unit_id ? "bg-muted" : ""}`}>
                  <td className="p-2 font-mono text-xs">
                    <button type="button" className="text-left hover:text-primary" title="Show the log of this unit" onClick={() => setUnitFilter(unitFilter === u.unit_id ? "" : u.unit_id)}>
                      {u.unit_id}{u.pilot ? " (pilot)" : ""}
                    </button>
                  </td>
                  <td className="p-2">{u.status}</td>
                  <td className="p-2 text-xs">{u.started_at ? (u.finished_at ? formatElapsed(new Date(u.finished_at).getTime() - new Date(u.started_at).getTime()) : since(u.started_at, now)) : "–"}</td>
                  <td className="p-2 text-xs">{u.outcome ?? "–"}</td>
                  <td className="p-2">{formatNumber(u.tokens)}</td>
                  <td className="p-2">{u.run_id ? <Link className="text-primary underline" to={`/runs/${u.run_id}/dsl`}>open</Link> : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="rounded-lg border border-border">
          <div className="flex items-center gap-2 border-b border-border p-2 text-sm">
            <h3 className="font-semibold">Activity log</h3>
            <span className="text-muted-foreground">newest first{unitFilter ? ` · unit ${unitFilter}` : " · all units"}</span>
            {unitFilter && <Button size="sm" variant="ghost" onClick={() => setUnitFilter("")}>show all</Button>}
            <a className="ml-auto text-primary underline" href={evalApi.logUrl(id)} download={`log_${id}.tsv`}>Download full log</a>
          </div>
          <ol className="h-[70vh] overflow-auto p-2 font-mono text-xs" aria-label="Activity log">
            {log.map((e, i) => (
              <li key={`${e.at}-${i}`} className={`flex gap-2 py-0.5 ${LEVEL_CLASS[e.level] ?? ""}`}>
                <span className="shrink-0 tabular-nums">{new Date(e.at).toLocaleTimeString()}</span>
                {e.unit_id && !unitFilter && <span className="shrink-0 text-foreground/70">[{e.unit_id}]</span>}
                <span className={e.level === "info" ? "text-foreground" : ""}>{e.message}</span>
              </li>
            ))}
            {!log.length && <li className="text-muted-foreground">No activity yet.</li>}
          </ol>
        </div>
      </div>
    </div>
  );
}
