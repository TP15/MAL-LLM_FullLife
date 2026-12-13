// Pieces shared by the tabs of the evaluation section.
import { EmptyState } from "@/components/common/Feedback";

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
