import { AlertTriangle, Info, XCircle } from "lucide-react";
import type { Diagnostic } from "@/lib/types";
import { cn } from "@/lib/utils";
import { EmptyState } from "./Feedback";

const ICON = { error: XCircle, warning: AlertTriangle, info: Info };
const TONE = { error: "text-error", warning: "text-warn", info: "text-info" };

/** Diagnostics table; rows with a "line N" location jump to that line (UI spec §6.1). */
export function DiagnosticsTable({ diagnostics, onLocate, groupByCode = false }: { diagnostics: Diagnostic[]; onLocate?: (d: Diagnostic) => void; groupByCode?: boolean }) {
  if (!diagnostics.length) return <EmptyState>No diagnostics – the validator found nothing to report.</EmptyState>;
  const order = { error: 0, warning: 1, info: 2 };
  const rows = [...diagnostics].sort((a, b) => order[a.severity] - order[b.severity] || (groupByCode ? a.code.localeCompare(b.code) : 0));
  let lastCode = "";
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-sm">
        <thead className="bg-card text-left text-xs text-muted-foreground">
          <tr>
            <th className="px-3 py-2">Severity</th>
            <th className="px-3 py-2">Code</th>
            <th className="px-3 py-2">Message</th>
            <th className="px-3 py-2">Location</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((d, i) => {
            const Icon = ICON[d.severity];
            const header = groupByCode && d.code !== lastCode;
            lastCode = d.code;
            const clickable = Boolean(onLocate && d.location);
            return [
              header ? (
                <tr key={`h-${d.code}-${i}`} className="bg-surface-elevated">
                  <td colSpan={4} className="px-3 py-1 font-mono text-xs text-muted-foreground">
                    {d.code} · {rows.filter((r) => r.code === d.code).length}
                  </td>
                </tr>
              ) : null,
              <tr
                key={i}
                className={cn("border-t border-border align-top", clickable && "cursor-pointer hover:bg-surface-hover")}
                onClick={() => clickable && onLocate!(d)}
                tabIndex={clickable ? 0 : undefined}
                onKeyDown={(e) => clickable && e.key === "Enter" && onLocate!(d)}
              >
                <td className={cn("px-3 py-2 whitespace-nowrap", TONE[d.severity])}>
                  <Icon className="mr-1 inline h-3.5 w-3.5" aria-hidden />
                  {d.severity}
                </td>
                <td className="px-3 py-2 font-mono text-xs">{d.code}</td>
                <td className="px-3 py-2">{d.message}</td>
                <td className="px-3 py-2 font-mono text-xs text-muted-foreground">{d.location ?? "–"}</td>
              </tr>,
            ];
          })}
        </tbody>
      </table>
    </div>
  );
}
