import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowRightLeft, Download, FlaskConical, FolderOpen, FolderPlus, GitBranch, Lock, Pencil, Plus, Trash2, Upload } from "lucide-react";
import { toast } from "sonner";
import { setCurrentProject, useCurrentProject } from "@/hooks/useProject";
import { AppHeader } from "@/components/layout/AppHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { StageStatusChip } from "@/components/common/StatusChip";
import { Banner, EmptyState } from "@/components/common/Feedback";
import { FileDropzone } from "@/components/common/FileDropzone";
import { notifyError } from "@/hooks/useAction";
import { api, ApiError, evalApi } from "@/lib/api";
import { formatNumber, formatTime } from "@/lib/format";
import { rememberUseCase, useCaseRunName, USE_CASE_INPUT } from "@/lib/useCase";
import { STAGE_LABEL, STAGE_NUMBER, STAGES } from "@/lib/types";
import type { BaseLanguagePreview, EvalCase, Project, RunSummary } from "@/lib/types";

const SELECT = "h-9 rounded-md border border-input bg-background px-2 text-sm";
const NEW_PROJECT = "__new__";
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

/** Runs with their branches nested under the run they were branched from (D-041). */
function RunTree({ runs, projects, showProject, onMoved }: { runs: RunSummary[]; projects: Project[]; showProject: boolean; onMoved: () => Promise<void> }) {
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
                    <Link to={`/runs/${r.forked_from.run_id}/dsl`} className="hover:text-primary">
                      {r.forked_from.run_name || r.forked_from.run_id.slice(0, 8)}
                    </Link>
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
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ProjectDialog({ open, project, onClose, onSaved }: { open: boolean; project: Project | null; onClose: () => void; onSaved: (p: Project) => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (open) {
      setName(project?.name ?? "");
      setDescription(project?.description ?? "");
    }
  }, [open, project]);
  const save = async () => {
    setBusy(true);
    try {
      const saved = project ? await api.updateProject(project.project_id, name.trim(), description) : await api.createProject(name.trim(), description);
      toast.success(project ? "Project saved" : "Project created");
      onSaved(saved);
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{project ? "Edit project" : "New project"}</DialogTitle>
          <DialogDescription>A project groups the runs of one modelling task and all branches created from them.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="project-name">Name</Label>
            <Input id="project-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Hospital ransomware study" className="glass-input" />
          </div>
          <div className="space-y-1">
            <Label htmlFor="project-description">Description (optional)</Label>
            <Textarea id="project-description" value={description} onChange={(e) => setDescription(e.target.value)} rows={4} placeholder="Goal, scope, sources…" className="glass-input" />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={save} disabled={busy || !name.trim()}>{busy ? "Saving…" : project ? "Save" : "Create project"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function DeleteProjectButton({ project, onDeleted }: { project: Project; onDeleted: () => void }) {
  const [open, setOpen] = useState(false);
  const remove = async () => {
    try {
      await api.deleteProject(project.project_id);
      toast.success("Project deleted");
      setOpen(false);
      onDeleted();
    } catch (error) {
      notifyError(error);
    }
  };
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)} disabled={project.run_count > 0} title={project.run_count > 0 ? "Move or remove its runs first" : "Delete the empty project"}>
        <Trash2 className="mr-2 h-4 w-4" /> Delete
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Delete project “{project.name}”?</DialogTitle>
            <DialogDescription>The project is empty; deleting it removes only the project itself.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="destructive" onClick={remove}>Delete</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function NewRunDialog({
  open,
  onOpenChange,
  projects,
  defaultProject,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  projects: Project[];
  defaultProject: string;
}) {
  const [projectId, setProjectId] = useState(defaultProject);
  const [newProject, setNewProject] = useState("");
  const [name, setName] = useState("");
  const [intent, setIntent] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [baseUrl, setBaseUrl] = useState("");
  const [basePreview, setBasePreview] = useState<BaseLanguagePreview | null>(null);
  const [checking, setChecking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [useCase, setUseCase] = useState("");
  const [loadedCase, setLoadedCase] = useState<string | null>(null);
  const navigate = useNavigate();
  const client = useQueryClient();
  const cases = useQuery({ queryKey: ["eval-cases"], queryFn: () => evalApi.cases(), enabled: open });
  const lifecycle: EvalCase[] = (cases.data ?? []).filter((c: EvalCase) => c.kind === "lifecycle");

  useEffect(() => {
    if (open) setProjectId(defaultProject);
  }, [open, defaultProject]);

  const loadUseCase = async () => {
    try {
      setIntent(await evalApi.caseFile(useCase, USE_CASE_INPUT.dsl!.file));
      setName(useCaseRunName(useCase));
      setLoadedCase(useCase);
    } catch (error) {
      notifyError(error);
    }
  };

  const create = async () => {
    setBusy(true);
    try {
      let target = projectId === NEW_PROJECT ? "" : projectId;
      if (projectId === NEW_PROJECT) target = (await api.createProject(newProject.trim(), "")).project_id;
      const { run_id } = await api.createRun(name.trim(), intent, files, baseUrl, target);
      if (loadedCase) rememberUseCase(run_id, loadedCase);
      await client.invalidateQueries({ queryKey: ["runs"] });
      await client.invalidateQueries({ queryKey: ["projects"] });
      onOpenChange(false);
      navigate(`/runs/${run_id}/dsl`);
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };

  const checkBase = async () => {
    setChecking(true);
    setBasePreview(null);
    try {
      setBasePreview(await api.previewBaseLanguage(baseUrl.trim()));
    } catch (error) {
      notifyError(error);
    } finally {
      setChecking(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>New run</DialogTitle>
          <DialogDescription>The intent is what stage 1 turns into a MAL language. It is stored verbatim in the LCO.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="run-project">Project</Label>
            <div className="flex gap-2">
              <select id="run-project" className={SELECT} value={projectId} onChange={(e) => setProjectId(e.target.value)}>
                {projects.map((p) => (
                  <option key={p.project_id} value={p.project_id}>{p.name}</option>
                ))}
                <option value={NEW_PROJECT}>+ New project…</option>
                <option value="">No project</option>
              </select>
              {projectId === NEW_PROJECT && (
                <Input aria-label="Name of the new project" value={newProject} onChange={(e) => setNewProject(e.target.value)} placeholder="Project name" className="glass-input" />
              )}
            </div>
            <p className="text-xs text-muted-foreground">Branches of this run stay in the same project.</p>
          </div>
          {lifecycle.length > 0 && (
            <div className="space-y-1">
              <Label htmlFor="run-usecase">Use case (optional)</Label>
              <div className="flex gap-2">
                <select id="run-usecase" className={SELECT} value={useCase} onChange={(e) => setUseCase(e.target.value)}>
                  <option value="">Choose a use case…</option>
                  {lifecycle.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.id} – {c.title}
                    </option>
                  ))}
                </select>
                <Button variant="outline" onClick={loadUseCase} disabled={!useCase}>
                  Load use case
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">
                {loadedCase
                  ? `Intent and name filled from ${loadedCase}. Stages 2 and 3 offer its system description and analysis question with one click.`
                  : "Fills the intent with the case's threat report; stages 2 and 3 then offer the case's other inputs."}
              </p>
            </div>
          )}
          <div className="space-y-1">
            <Label htmlFor="run-name">Name</Label>
            <Input id="run-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. demo-webshop" className="glass-input" />
          </div>
          <div className="space-y-1">
            <Label htmlFor="run-intent">Intent</Label>
            <Textarea
              id="run-intent"
              value={intent}
              onChange={(e) => setIntent(e.target.value)}
              rows={8}
              placeholder="Describe the threats, the domain and what the language must cover (e.g. paste a CTI report)…"
              className="glass-input"
            />
            <p className="flex items-center gap-1 text-xs text-warn">
              <Lock className="h-3 w-3" aria-hidden /> The intent cannot be edited later – it is the immutable user intent of the run.
            </p>
          </div>
          <FileDropzone files={files} onChange={setFiles} />
          <div className="space-y-1">
            <Label htmlFor="run-base">Base language (optional)</Label>
            <div className="flex gap-2">
              <Input
                id="run-base"
                value={baseUrl}
                onChange={(e) => {
                  setBaseUrl(e.target.value);
                  setBasePreview(null);
                }}
                placeholder="https://github.com/mal-lang/coreLang"
                className="glass-input"
              />
              <Button variant="outline" onClick={checkBase} disabled={checking || !baseUrl.trim()}>
                {checking ? "Checking…" : "Check"}
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">
              GitHub link of an existing MAL language (repository, folder or .mal file). Stage 1 then extends it through
              inheritance instead of starting from scratch.
            </p>
            {basePreview && (
              <p className="text-xs text-ok" data-testid="base-preview">
                {basePreview.language_id} {basePreview.version} · {basePreview.assets.length} assets ·{" "}
                {basePreview.association_count} associations · {basePreview.files.length} files ·{" "}
                {basePreview.commit_sha ? basePreview.commit_sha.slice(0, 12) : basePreview.ref}
              </p>
            )}
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={create} disabled={busy || !intent.trim() || (projectId === NEW_PROJECT && !newProject.trim())}>
            {busy ? "Creating…" : "Create run"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
