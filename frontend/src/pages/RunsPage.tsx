import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { FlaskConical, FolderPlus, Pencil, Plus, Upload } from "lucide-react";
import { toast } from "sonner";
import { setCurrentProject, useCurrentProject } from "@/hooks/useProject";
import { AppHeader } from "@/components/layout/AppHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Banner, EmptyState } from "@/components/common/Feedback";
import { notifyError } from "@/hooks/useAction";
import { api, ApiError } from "@/lib/api";
import { formatTime } from "@/lib/format";
import { RunTree } from "@/components/runs/RunTree";
import { DeleteProjectButton, ProjectDialog } from "@/components/runs/ProjectDialogs";
import { NewRunDialog } from "@/components/runs/NewRunDialog";

/** Search-parameter values of the project filter besides project ids. */
const ALL = "";
const NONE = "none";

/** Projects and their runs (UI spec §4.3, D-049): a project groups runs and all their branches. */
export default function RunsPage() {
  const [params, setParams] = useSearchParams();
  const stored = useCurrentProject();
  // the URL wins (links to a project); otherwise the project chosen in the header (D-053)
  const projectsQuery = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const known = (id: string) => id === NONE || !projectsQuery.data || projectsQuery.data.projects.some((p) => p.project_id === id);
  const selected = params.get("project") ?? (known(stored) ? stored : ALL);
  const runsQuery = useQuery({ queryKey: ["runs", selected], queryFn: () => api.runs(selected || undefined) });
  const [projectDialog, setProjectDialog] = useState<"new" | "edit" | null>(null);
  const navigate = useNavigate();
  const client = useQueryClient();
  const importInput = useRef<HTMLInputElement>(null);

  const projects = projectsQuery.data?.projects ?? [];
  const userProjects = projects.filter((p) => p.kind === "user");
  const evalProjects = projects.filter((p) => p.kind === "evaluation");
  const current = projects.find((p) => p.project_id === selected) ?? null;
  const newRunOpen = params.get("new") === "1";
  const runs = runsQuery.data;

  const select = (project: string) => {
    setCurrentProject(project);
    setParams(project ? { project } : {});
  };
  const refresh = async () => {
    await client.invalidateQueries({ queryKey: ["runs"] });
    await client.invalidateQueries({ queryKey: ["projects"] });
  };

  const importRun = async (file: File | undefined) => {
    if (!file) return;
    try {
      const { run_id } = await api.importRun(file, current?.project_id ?? "");
      await refresh();
      toast.success("Run imported");
      navigate(`/runs/${run_id}/dsl`);
    } catch (error) {
      notifyError(error);
    }
  };

  const total = projects.reduce((n, p) => n + p.run_count, 0) + (projectsQuery.data?.unassigned.run_count ?? 0);
  const title = current ? current.name : selected === NONE ? "Runs without a project" : "All runs";

  return (
    <div className="min-h-screen">
      <AppHeader />
      <main className="mx-auto grid max-w-workspace gap-6 px-4 py-8 lg:grid-cols-[16rem_minmax(0,1fr)]">
        <aside className="space-y-4" aria-label="Projects">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Projects</h2>
            <Button size="sm" variant="ghost" onClick={() => setProjectDialog("new")} aria-label="New project">
              <FolderPlus className="h-4 w-4" />
            </Button>
          </div>
          <nav className="space-y-1 text-sm">
            <SidebarItem active={selected === ALL} onClick={() => select(ALL)} label="All runs" count={total} />
            {userProjects.map((p) => (
              <SidebarItem key={p.project_id} active={selected === p.project_id} onClick={() => select(p.project_id)} label={p.name} count={p.run_count} />
            ))}
            {!userProjects.length && !projectsQuery.isLoading && (
              <p className="px-2 py-1 text-xs text-muted-foreground">No project yet.</p>
            )}
            <SidebarItem active={selected === NONE} onClick={() => select(NONE)} label="Without project" count={projectsQuery.data?.unassigned.run_count ?? 0} muted />
          </nav>
          {evalProjects.length > 0 && (
            <details className="text-sm" open={!!current && current.kind === "evaluation"}>
              <summary className="cursor-pointer px-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Evaluation ({evalProjects.length})
              </summary>
              <nav className="mt-1 space-y-1">
                {evalProjects.map((p) => (
                  <SidebarItem key={p.project_id} active={selected === p.project_id} onClick={() => select(p.project_id)} label={p.name} count={p.run_count} />
                ))}
              </nav>
            </details>
          )}
        </aside>

        <section className="min-w-0 space-y-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-2xl font-semibold">{title}</h1>
                {current && <Badge variant="outline">{current.kind === "evaluation" ? "evaluation" : "project"}</Badge>}
              </div>
              <p className="max-w-3xl text-sm text-muted-foreground">
                {current
                  ? current.description || "No description."
                  : "Each run walks from a threat description to a MAL language, an instance model and a simulation report – with a human gate between stages."}
              </p>
              {current && (
                <p className="mt-1 text-xs text-muted-foreground">
                  {current.run_count} runs, of which {current.branch_count} branches · created {formatTime(current.created_at)}
                  {current.last_activity ? ` · last activity ${formatTime(current.last_activity)}` : ""}
                </p>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              {current?.kind === "user" && (
                <>
                  <Button variant="outline" onClick={() => setProjectDialog("edit")}>
                    <Pencil className="mr-2 h-4 w-4" /> Edit
                  </Button>
                  <DeleteProjectButton project={current} onDeleted={() => { select(ALL); void refresh(); }} />
                </>
              )}
              {current?.kind === "evaluation" && (
                <Button variant="outline" asChild>
                  <Link to="/eval"><FlaskConical className="mr-2 h-4 w-4" /> Evaluation</Link>
                </Button>
              )}
              <Button variant="outline" asChild>
                <Link to="/classic">Classic mode</Link>
              </Button>
              <Button variant="outline" onClick={() => importInput.current?.click()}>
                <Upload className="mr-2 h-4 w-4" /> Import
              </Button>
              <input ref={importInput} type="file" accept=".json,application/json" className="hidden" onChange={(e) => importRun(e.target.files?.[0])} />
              <Button className="glow-button" onClick={() => setParams({ ...(selected ? { project: selected } : {}), new: "1" })}>
                <Plus className="mr-2 h-4 w-4" /> New run
              </Button>
            </div>
          </div>

          {!projectsQuery.isLoading && !userProjects.length && selected === ALL && (
            <div className="rounded-xl border border-primary/40 bg-primary/5 p-4">
              <h2 className="font-semibold">Start with a project</h2>
              <p className="mt-1 text-sm text-muted-foreground">
                A project keeps the runs of one modelling task together, with every branch you create from them. Create one, then start its first run.
              </p>
              <Button className="mt-3" onClick={() => setProjectDialog("new")}>
                <FolderPlus className="mr-2 h-4 w-4" /> New project
              </Button>
            </div>
          )}

          {runsQuery.isLoading ? (
            <p className="text-muted-foreground">Loading runs…</p>
          ) : runsQuery.error ? (
            <Banner tone="error" title="The runs could not be loaded.">
              {runsQuery.error instanceof ApiError ? `${runsQuery.error.code}: ${runsQuery.error.message}` : String(runsQuery.error)}
            </Banner>
          ) : !runs?.length ? (
            <EmptyState>{current ? "No runs in this project yet. Start one with \"New run\"." : "No runs yet. Start with \"New run\": describe the threat landscape you want to model."}</EmptyState>
          ) : (
            <RunTree runs={runs} projects={projects} showProject={!current && selected !== NONE} onMoved={refresh} />
          )}
        </section>
      </main>
      <NewRunDialog
        open={newRunOpen}
        onOpenChange={(v) => setParams({ ...(selected ? { project: selected } : {}), ...(v ? { new: "1" } : {}) })}
        projects={userProjects}
        defaultProject={current?.kind === "user" ? current.project_id : selected === NONE ? "" : userProjects[0]?.project_id ?? ""}
      />
      <ProjectDialog
        open={projectDialog !== null}
        project={projectDialog === "edit" ? current : null}
        onClose={() => setProjectDialog(null)}
        onSaved={async (p) => {
          setProjectDialog(null);
          await refresh();
          select(p.project_id);
        }}
      />
    </div>
  );
}

function SidebarItem({ active, onClick, label, count, muted }: { active: boolean; onClick: () => void; label: string; count: number; muted?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      className={`flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left hover:bg-surface-hover ${active ? "bg-primary/10 font-medium text-primary" : muted ? "text-muted-foreground" : ""}`}
    >
      <span className="truncate">{label}</span>
      <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{count}</span>
    </button>
  );
}
