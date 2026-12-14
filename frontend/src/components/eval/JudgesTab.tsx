import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { PromptButton } from "@/components/common/PromptView";
import { JudgesExplain } from "@/components/eval/Explain";
import { EmptyState } from "@/components/common/Feedback";
import { Input } from "@/components/ui/input";
import { evalApi } from "@/lib/api";
import { JudgeFailures, SimpleTable } from "@/components/eval/shared";

// ---- judges (FR-24) -------------------------------------------------------------------------------------

export function JudgesTab({ id }: { id: string }) {
  const judges = useQuery({ queryKey: ["eval", "judges", id], queryFn: () => evalApi.judges(id) });
  const j = judges.data;
  if (!j) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const groups = new Map<string, { self: number[]; other: number[] }>();
  for (const m of j.matrix) {
    const v = m.f1 ?? m.semantic_errors_lenient;
    if (v === null || v === undefined) continue;
    const g = groups.get(m.scorer) ?? { self: [], other: [] };
    (m.self ? g.self : g.other).push(v);
    groups.set(m.scorer, g);
  }
  const mean = (xs: number[]) => (xs.length ? (xs.reduce((a, b) => a + b, 0) / xs.length).toFixed(3) : "–");
  return (
    <div className="space-y-4">
      <JudgesExplain />
      <JudgeFailures id={id} status={j.judge_status} />
      {!Object.keys(j.agreement).length && <EmptyState>No judged scores. This experiment has no judged scorers or has not been scored yet.</EmptyState>}
      {!!Object.keys(j.agreement).length && (
        <>
          <h2 className="font-semibold">Agreement of the judges (Krippendorff's alpha)</h2>
          <div className="overflow-auto rounded-lg border border-border">
            <table className="w-full text-sm">
              <thead><tr className="border-b border-border text-left text-muted-foreground"><th className="p-2">Decision type</th><th className="p-2">Level</th><th className="p-2">Alpha</th><th className="p-2">Decisions</th><th className="p-2">Uncertain</th></tr></thead>
              <tbody>
                {Object.entries(j.agreement).map(([type, a]) => (
                  <tr key={type} className="border-b border-border/50">
                    <td className="p-2 font-mono text-xs">{type}</td>
                    <td className="p-2">{a.level}</td>
                    <td className="p-2">
                      <span className="inline-block min-w-[4rem] rounded px-2 py-0.5 tabular-nums" style={{ background: `hsl(var(--primary) / ${Math.max(0.08, a.alpha ?? 0) * 0.6})` }} title={a.alpha !== null && a.alpha < 0.4 ? "below 0.4: report to the owner (spec §9)" : undefined}>
                        {a.alpha === null ? "–" : a.alpha.toFixed(3)}
                      </span>
                    </td>
                    <td className="p-2">{a.decisions}</td>
                    <td className="p-2">{a.uncertain}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h2 className="font-semibold">Self vs. other family (mean per record)</h2>
          <SimpleTable columns={["Scorer", "Self-judged", "Other families"]} rows={[...groups.entries()].map(([s, g]) => [s, mean(g.self), mean(g.other)])} />
          <h2 className="font-semibold">Uncertain decisions ({j.uncertain.length})</h2>
          <SimpleTable
            columns={["Unit", "Type", "Key", ...j.judges]}
            rows={j.uncertain.slice(0, 100).map((u) => [u.unit_id, u.type, u.key, ...j.judges.map((name) => (name in u.answers ? String(u.answers[name] ?? "–") : j.judge_status[name]?.failed ? "failed" : "–"))])}
          />
        </>
      )}
      <JudgeCalls id={id} />
    </div>
  );
}

/** Every judge call with its prompt and answer (D-050). */
function JudgeCalls({ id }: { id: string }) {
  const calls = useQuery({ queryKey: ["eval", "judge-calls", id], queryFn: () => evalApi.judgeCalls(id) });
  const [filter, setFilter] = useState("");
  const rows = (calls.data ?? []).filter((c) => !filter || `${c.unit_id} ${c.scorer} ${c.judge} ${c.call}`.toLowerCase().includes(filter.toLowerCase()));
  if (!calls.data?.length) return null;
  return (
    <section className="space-y-2" aria-label="Judge calls">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">Judge calls ({calls.data.length})</h2>
        <span className="text-xs text-muted-foreground">System prompt, prompt and raw answer of every judge call. Templates: <Link to="/prompts#eval.expert.system" className="underline">Prompts</Link>.</span>
        <Input aria-label="Filter judge calls" placeholder="Filter (unit, scorer, judge)…" className="glass-input ml-auto h-8 w-64" value={filter} onChange={(e) => setFilter(e.target.value)} />
      </div>
      <div className="max-h-96 overflow-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-card"><tr className="border-b border-border text-left text-muted-foreground"><th className="p-2">Unit</th><th className="p-2">Scorer</th><th className="p-2">Judge</th><th className="p-2">Call</th><th className="p-2" /></tr></thead>
          <tbody>
            {rows.slice(0, 300).map((c) => (
              <tr key={`${c.unit_id}-${c.judge}-${c.call}-${c.call_sha256}`} className="border-b border-border/50">
                <td className="p-2 font-mono text-xs">{c.unit_id}</td>
                <td className="p-2">{c.scorer}</td>
                <td className="p-2">{c.judge}</td>
                <td className="p-2 font-mono text-xs">{c.call}</td>
                <td className="p-1 text-right">
                  <PromptButton queryKey={["judge", id, c.call_sha256]} load={() => evalApi.judgeCall(id, c.call_sha256)} title={`${c.scorer} · ${c.judge} · ${c.call} · ${c.unit_id}`} label="View" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > 300 && <p className="text-xs text-muted-foreground">First 300 of {rows.length}; use the filter.</p>}
    </section>
  );
}
