import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ResultsExplain } from "@/components/eval/Explain";
import { Banner } from "@/components/common/Feedback";
import { evalApi, type EvalTableId } from "@/lib/api";
import type { EvalExperiment, EvalTable } from "@/lib/types";
import { JudgeFailures, SELECT, SimpleTable } from "@/components/eval/shared";

// ---- results (FR-30, FR-31) ----------------------------------------------------------------------------

function leadingNumber(cell: string): number | null {
  const m = /^-?\d+(\.\d+)?/.exec(cell.trim());
  return m ? Number(m[0]) : null;
}

export function ResultsTab({ id, all }: { id: string; all: EvalExperiment[] }) {
  const [table, setTable] = useState<EvalTableId>("A");
  const [rescored, setRescored] = useState("");
  const [also, setAlso] = useState("");
  const [column, setColumn] = useState(-1);
  const lastPilot = !!all.find((x) => x.id === id)?.last_start_pilot;
  const [pilotChoice, setPilotChoice] = useState<{ id: string; on: boolean } | null>(null);
  const pilot = pilotChoice?.id === id ? pilotChoice.on : lastPilot;
  const result = useQuery({ queryKey: ["eval", "table", id, table, rescored, pilot, also], queryFn: () => evalApi.table(id, table, rescored || null, pilot, also ? [also] : []) });
  const t = result.data;
  const judges = useQuery({ queryKey: ["eval", "judges", id], queryFn: () => evalApi.judges(id) });
  const numeric = useMemo(() => (t ? t.columns.map((_, i) => i).filter((i) => i > 0 && t.rows.some((r) => leadingNumber(r[i]) !== null)) : []), [t]);
  const chartColumn = column >= 0 && numeric.includes(column) ? column : numeric[0] ?? -1;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Table" className={SELECT} value={table} onChange={(e) => setTable(e.target.value as EvalTableId)}>
          <option value="A">Table A – case R (A-SYN, A-ROLE)</option>
          <option value="B">Table B – T1–T5 per judge (A-SEM)</option>
          <option value="C">Table C – lifecycle cases (B-ADH)</option>
          <option value="P">Table P – probes per context mode (B-ADH)</option>
          <option value="D">Table D – override at the gate (B-OVR)</option>
        </select>
        <select aria-label="Companion experiment" className={SELECT} value={also} onChange={(e) => setAlso(e.target.value)} title="Table A: the role-fix experiment (A-ROLE); table D: the B-ADH experiment that gives the artifact_only level">
          <option value="">no companion</option>
          {all.filter((x) => x.id !== id && x.generation !== "none").map((x) => <option key={x.id} value={x.id}>with: {x.id}</option>)}
        </select>
        <select aria-label="Re-scored ER 2025 outputs" className={SELECT} value={rescored} onChange={(e) => setRescored(e.target.value)}>
          <option value="">no re-scored ER rows</option>
          {all.filter((x) => x.generation === "none").map((x) => <option key={x.id} value={x.id}>re-scored: {x.id}</option>)}
        </select>
        <label className="flex items-center gap-2 text-sm" title="Pilot units: one case, one repetition per condition (a smoke test)">
          <input type="checkbox" checked={pilot} onChange={(e) => setPilotChoice({ id, on: e.target.checked })} /> Pilot results
        </label>
        {(["csv", "md", "tex"] as const).map((f) => (
          <a key={f} className="text-sm link" href={evalApi.tableUrl(id, table, f, rescored || null, pilot, also ? [also] : [])} download={`table_${table}_${id}.${f}`}>{f.toUpperCase()}</a>
        ))}
      </div>
      <JudgeFailures id={id} status={judges.data?.judge_status} />
      {result.error && <Banner tone="error" title="The table could not be built">{String((result.error as Error).message)}</Banner>}
      {t && (
        <>
          <h2 className="font-semibold">Table {t.id}. {t.title}</h2>
          <SimpleTable columns={t.columns} rows={t.rows} />
          <div className="text-xs text-muted-foreground">{t.footer.map((f) => <p key={f}>{f}</p>)}</div>
          <ResultsExplain columns={t.columns} />
          {chartColumn >= 0 && (
            <div className="space-y-2">
              <div className="flex items-center gap-2 text-sm">
                <span>Chart:</span>
                <select aria-label="Chart column" className={SELECT} value={chartColumn} onChange={(e) => setColumn(Number(e.target.value))}>
                  {numeric.map((i) => <option key={i} value={i}>{t.columns[i]}</option>)}
                </select>
              </div>
              <BarChart table={t} column={chartColumn} />
            </div>
          )}
        </>
      )}
    </div>
  );
}

/** One measure per row (median), horizontal bars; the table above is the exact view. */
function BarChart({ table, column }: { table: EvalTable; column: number }) {
  const rows = table.rows.map((r) => ({ label: table.columns[1] === "Condition" ? `${r[0]} · ${r[1]}` : r[0], value: leadingNumber(r[column]), text: r[column] }));
  const max = Math.max(1e-9, ...rows.map((r) => Math.abs(r.value ?? 0)));
  return (
    <figure aria-label={`${table.columns[column]} per row`} className="space-y-1">
      <figcaption className="text-sm font-medium">{table.columns[column]} (median per row)</figcaption>
      {rows.map((r, i) => (
        <div key={i} className="grid grid-cols-[minmax(8rem,16rem)_1fr_7rem] items-center gap-2 text-xs" title={`${r.label}: ${r.text}`}>
          <span className="truncate text-muted-foreground">{r.label}</span>
          <div className="h-3">
            {r.value !== null && <div className="h-3 rounded-r bg-primary" style={{ width: `${(Math.abs(r.value) / max) * 100}%`, minWidth: r.value ? 2 : 0 }} />}
          </div>
          <span className="tabular-nums">{r.text}</span>
        </div>
      ))}
    </figure>
  );
}
