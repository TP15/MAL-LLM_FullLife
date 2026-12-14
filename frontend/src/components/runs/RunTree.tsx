import { useMemo } from "react";
import { Link } from "react-router-dom";
import { ArrowRightLeft, Download, FolderOpen, GitBranch } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { StageStatusChip } from "@/components/common/StatusChip";
import { DeleteRunButton } from "@/components/runs/DeleteRunButton";
import { notifyError } from "@/hooks/useAction";
import { api } from "@/lib/api";
import { formatNumber, formatTime } from "@/lib/format";
import { STAGE_LABEL, STAGE_NUMBER, STAGES } from "@/lib/types";
import type { Project, RunSummary } from "@/lib/types";

/** Runs with their branches nested under the run they were branched from (D-041). */
export function RunTree({ runs, projects, showProject, onMoved }: { runs: RunSummary[]; projects: Project[]; showProject: boolean; onMoved: () => Promise<void> }) {
  const branchCount = useMemo(() => {
    const count = new Map<string, number>();
    for (const r of runs) if (r.forked_from) count.set(r.forked_from.run_id, (count.get(r.forked_from.run_id) ?? 0) + 1);
    return count;
  }, [runs]);
  const rows = useMemo(() => {
    const ids = new Set(runs.map((r) => r.run_id));
    const children = new Map<string, RunSummary[]>();
    const roots: RunSummary[] = [];
    for (const r of runs) {
      const parent = r.forked_from?.run_id;
      if (parent && ids.has(parent)) children.set(parent, [...(children.get(parent) ?? []), r]);
      else roots.push(r);
    }
    const out: { run: RunSummary; depth: number }[] = [];
    const walk = (r: RunSummary, depth: number) => {
      out.push({ run: r, depth });
      [...(children.get(r.run_id) ?? [])].reverse().forEach((c) => walk(c, depth + 1));
    };
    roots.forEach((r) => walk(r, 0));
    return out;
  }, [runs]);
  const names = new Map(projects.map((p) => [p.project_id, p.name]));
  const move = async (run: RunSummary, projectId: string | null) => {
    try {
      await api.moveRun(run.run_id, projectId);
      toast.success(projectId ? `Moved to ${names.get(projectId) ?? projectId}` : "Removed from the project");
      await onMoved();
    } catch (error) {
      notifyError(error);
    }
  };
  return (
    <div className="overflow-x-auto rounded-xl border border-border">
      <table className="w-full text-sm">
        <thead className="bg-card text-left text-xs text-muted-foreground">
          <tr>
            <th className="px-4 py-2">Run</th>
            {showProject && <th className="px-4 py-2">Project</th>}
            <th className="px-4 py-2">Created</th>
            <th className="px-4 py-2">Intent</th>
            <th className="px-4 py-2">Stages</th>
            <th className="px-4 py-2 text-right">Tokens</th>
            <th className="px-4 py-2">Last activity</th>
            <th className="px-4 py-2" />
          </tr>
        </thead>
        <tbody>
          {rows.map(({ run: r, depth }) => (
            <tr key={r.run_id} className="border-t border-border hover:bg-surface-hover">
              <td className="px-4 py-2" style={{ paddingLeft: `${1 + depth * 1.5}rem` }}>
                <span className="flex items-center gap-1">
                  {depth > 0 && <GitBranch className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-label="branch" />}
                  <Link to={`/runs/${r.run_id}/dsl`} className="font-medium hover:text-primary">
                    {r.name || r.run_id.slice(0, 8)}
                  </Link>
                </span>
                {r.forked_from && (
                  <span className="block text-xs text-muted-foreground">
                    branch of{" "}
                    {r.parent_deleted ? (
                      <span title="This run was deleted">{r.forked_from.run_name || r.forked_from.run_id.slice(0, 8)} (deleted)</span>
                    ) : (
                      <Link to={`/runs/${r.forked_from.run_id}/dsl`} className="hover:text-primary">
                        {r.forked_from.run_name || r.forked_from.run_id.slice(0, 8)}
                      </Link>
                    )}
                    , reworks stage {STAGE_NUMBER[r.forked_from.stage]} ({STAGE_LABEL[r.forked_from.stage]})
                  </span>
                )}
                {r.eval_tag && (
                  <span className="block text-xs text-muted-foreground" title={`unit ${r.eval_tag.unit_id}`}>
                    evaluation: {r.eval_tag.experiment_id}
                  </span>
                )}
              </td>
              {showProject && (
                <td className="px-4 py-2 text-xs text-muted-foreground">
                  {r.project_id ? (
                    <Link to={`/?project=${encodeURIComponent(r.project_id)}`} className="hover:text-primary">
                      {names.get(r.project_id) ?? r.project_id}
                    </Link>
                  ) : (
                    "–"
                  )}
                </td>
              )}
              <td className="px-4 py-2 whitespace-nowrap text-muted-foreground">{formatTime(r.created_at)}</td>
              <td className="max-w-xs truncate px-4 py-2">{r.intent_preview.split("\n")[0]}</td>
              <td className="px-4 py-2">
                <div className="flex flex-wrap gap-1">
                  {STAGES.map((s) => (
                    <span key={s} className="inline-flex items-center gap-1" title={`Stage ${STAGE_NUMBER[s]}: ${STAGE_LABEL[s]}`}>
                      <span className="text-xs text-muted-foreground">{STAGE_NUMBER[s]}</span>
                      <StageStatusChip status={r.stage_status[s]} />
                    </span>
                  ))}
                </div>
              </td>
              <td className="px-4 py-2 text-right font-mono text-xs">{formatNumber(r.total_tokens)}</td>
              <td className="px-4 py-2 whitespace-nowrap text-muted-foreground">{formatTime(r.last_activity)}</td>
              <td className="px-4 py-2">
                <div className="flex justify-end gap-1">
                  <Button variant="ghost" size="sm" asChild aria-label="Open run">
                    <Link to={`/runs/${r.run_id}/dsl`}>
                      <FolderOpen className="h-4 w-4" />
                    </Link>
                  </Button>
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="sm" aria-label="Move run to another project">
                        <ArrowRightLeft className="h-4 w-4" />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="w-64">
                      <DropdownMenuLabel>Move to project</DropdownMenuLabel>
                      {projects
                        .filter((p) => p.kind === "user" && p.project_id !== r.project_id)
                        .map((p) => (
                          <DropdownMenuItem key={p.project_id} onSelect={() => move(r, p.project_id)}>
                            <span className="truncate">{p.name}</span>
                          </DropdownMenuItem>
                        ))}
                      {r.project_id && (
                        <>
                          <DropdownMenuSeparator />
                          <DropdownMenuItem onSelect={() => move(r, null)}>Remove from project</DropdownMenuItem>
                        </>
                      )}
                    </DropdownMenuContent>
                  </DropdownMenu>
                  <Button variant="ghost" size="sm" asChild aria-label="Export run as JSON">
                    <a href={api.exportUrl(r.run_id)} download={`run-${r.run_id}.json`}>
                      <Download className="h-4 w-4" />
                    </a>
                  </Button>
                  <DeleteRunButton run={r} branches={branchCount.get(r.run_id) ?? 0} onDeleted={onMoved} />
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
