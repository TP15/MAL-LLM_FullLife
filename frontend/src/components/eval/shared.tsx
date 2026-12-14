// Pieces shared by the tabs of the evaluation section.
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Banner, EmptyState } from "@/components/common/Feedback";
import { Button } from "@/components/ui/button";
import { notifyError } from "@/hooks/useAction";
import { useSettings } from "@/hooks/useSettings";
import { evalApi, evalKeyHeaders } from "@/lib/api";
import type { JudgeStatus } from "@/lib/types";

export const SELECT = "h-9 rounded-md border border-input bg-background px-2 text-sm";
export function NoExperiment() {
  return <EmptyState>No experiment yet. Create one from a template in the Experiments tab.</EmptyState>;
}

export function SimpleTable({ columns, rows }: { columns: string[]; rows: string[][] }) {
  return (
    <div className="overflow-auto rounded-lg border border-border">
      <table className="w-full text-sm">
        <thead><tr className="border-b border-border text-left text-muted-foreground">{columns.map((c) => <th key={c} className="p-2 font-medium">{c}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i} className="border-b border-border/50">{r.map((c, k) => <td key={k} className="p-2 tabular-nums">{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

/** Judges whose records failed (D-067): they are left out of the majority and the headline, so say so. */
export function JudgeFailures({ id, status }: { id: string; status: Record<string, JudgeStatus> | undefined }) {
  const { settings } = useSettings();
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const failed = Object.entries(status ?? {}).filter(([, s]) => s.failed > 0);
  if (!failed.length) return null;
  const retry = async () => {
    setBusy(true);
    try {
      const r = await evalApi.score(id, evalKeyHeaders(settings.providers));
      if (r.errors) toast.error(`${r.errors} records still failed`, { description: r.first_errors[0] });
      else toast.success("Scored again");
      await client.invalidateQueries({ queryKey: ["eval"] });
    } catch (e) {
      notifyError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Banner
      tone="error"
      title={`${failed.length === 1 ? "A judge" : `${failed.length} judges`} failed`}
      actions={<Button size="sm" variant="outline" disabled={busy} onClick={retry}>{busy ? "Scoring…" : "Score again"}</Button>}
    >
      <ul className="space-y-1">
        {failed.map(([judge, s]) => (
          <li key={judge}>
            <strong>{judge}</strong>: {s.failed} of {s.valid + s.failed} records failed and are not in the majority or the
            headline. {s.first_error && <span className="font-mono text-xs">{s.first_error}</span>}
          </li>
        ))}
      </ul>
      <p className="mt-1">Score again repeats only the failed records; the languages are not generated again and stored answers of the other judges are reused.</p>
    </Banner>
  );
}
