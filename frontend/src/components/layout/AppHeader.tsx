import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { ChevronsUpDown, Plus, Settings } from "lucide-react";
import type { ReactNode } from "react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { setCurrentProject, useCurrentProject } from "@/hooks/useProject";
import { useSettings } from "@/hooks/useSettings";
import { api } from "@/lib/api";
import { STAGES, type RunSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { SettingsDialog } from "./SettingsDialog";

/** Logo: the MAL-LLM helmet and word mark, flat (D-064). */
export function Logo({ asLink = true }: { asLink?: boolean }) {
  const mark = (
    <span className="flex items-center gap-2">
      <img src="/helmet-2.svg" alt="" className="h-6 w-6 shrink-0 object-contain" />
      <span className="text-[17px] font-semibold tracking-tight">
        <span>MAL</span>
        <span className="text-muted-foreground">-LLM</span>
      </span>
    </span>
  );
  return asLink ? (
    <Link to="/" aria-label="MAL-LLM home">
      {mark}
    </Link>
  ) : (
    mark
  );
}

/** Project switcher (D-053): the current project scopes the Runs page, the Evaluation page and new runs. */
function ProjectSwitcher() {
  const current = useCurrentProject();
  const navigate = useNavigate();
  const location = useLocation();
  const { data } = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const projects = data?.projects ?? [];
  const known = projects.find((p) => p.project_id === current);
  const label = known ? known.name : current === "none" ? "Without project" : "All projects";
  const choose = (id: string) => {
    setCurrentProject(id);
    // on the Runs page the project is also in the URL; elsewhere the page reads the stored choice
    if (location.pathname === "/") navigate(id ? `/?project=${encodeURIComponent(id)}` : "/");
  };
  const user = projects.filter((p) => p.kind === "user");
  const evaluation = projects.filter((p) => p.kind === "evaluation");
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-1.5 text-left hover:bg-surface-hover"
          aria-label="Select project"
        >
          <span className="min-w-0">
            <span className="label-quiet block">Project</span>
            <span className="block truncate text-[13.5px]">{label}</span>
          </span>
          <ChevronsUpDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-[70vh] w-72 overflow-auto">
        <DropdownMenuItem onSelect={() => choose("")}>All projects</DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuLabel>Projects</DropdownMenuLabel>
        {user.map((p) => (
          <DropdownMenuItem key={p.project_id} onSelect={() => choose(p.project_id)}>
            <span className="truncate">{p.name}</span>
            <span className="ml-auto pl-2 text-xs text-muted-foreground">{p.run_count}</span>
          </DropdownMenuItem>
        ))}
        {!user.length && <p className="px-2 py-1 text-xs text-muted-foreground">No project yet.</p>}
        {evaluation.length > 0 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Evaluation (one per older experiment)</DropdownMenuLabel>
            {evaluation.map((p) => (
              <DropdownMenuItem key={p.project_id} onSelect={() => choose(p.project_id)}>
                <span className="truncate">{p.name}</span>
                <span className="ml-auto pl-2 text-xs text-muted-foreground">{p.run_count}</span>
              </DropdownMenuItem>
            ))}
          </>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => navigate("/")}>Manage projects…</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

const navItem = (active: boolean) =>
  cn(
    "flex items-center justify-between gap-2 rounded-md px-2.5 py-1.5 text-[13.5px] transition-colors",
    active ? "bg-surface-hover text-foreground" : "text-muted-foreground hover:bg-surface-hover hover:text-foreground",
  );

function approvedCount(r: RunSummary): number {
  return STAGES.filter((s) => r.stage_status[s] === "approved").length;
}

/** Recent runs of the current project, with how many of the three gates are passed. */
function RecentRuns({ activeRunId }: { activeRunId?: string }) {
  const project = useCurrentProject();
  const { data: runs } = useQuery({ queryKey: ["runs", project], queryFn: () => api.runs(project || undefined) });
  const recent = (runs ?? []).filter((r) => !r.eval_tag).slice(0, 8);
  return (
    <nav aria-label="Recent runs" className="hidden flex-col gap-px lg:flex">
      <div className="label-quiet px-2.5 pb-1 pt-5">Recent runs</div>
      {recent.map((r) => (
        <Link key={r.run_id} to={`/runs/${r.run_id}/dsl`} className={navItem(r.run_id === activeRunId)} title={r.intent_preview.split("\n")[0]}>
          <span className="truncate">{r.name || r.intent_preview.split("\n")[0] || r.run_id.slice(0, 8)}</span>
          <span className="shrink-0 text-xs text-muted-foreground" aria-label={`${approvedCount(r)} of 3 gates passed`}>
            {approvedCount(r)}/3
          </span>
        </Link>
      ))}
      {!recent.length && <p className="px-2.5 text-xs text-muted-foreground">No runs yet.</p>}
      <Link to="/?new=1" className={cn(navItem(false), "text-link hover:text-link")}>
        <span className="flex items-center gap-1.5">
          <Plus className="h-3.5 w-3.5" aria-hidden /> Start a new run
        </span>
      </Link>
    </nav>
  );
}

/** Side navigation (D-064): quiet, out of the way; content wins the attention. */
function Sidebar({ runId }: { runId?: string }) {
  const { settings, provider, mainModel, setOpen } = useSettings();
  return (
    <aside
      className="flex shrink-0 flex-wrap items-center gap-1 border-b border-border bg-sidebar px-3 py-2 lg:sticky lg:top-0 lg:h-screen lg:w-[232px] lg:flex-col lg:flex-nowrap lg:items-stretch lg:overflow-y-auto lg:border-b-0 lg:border-r lg:px-3 lg:py-4"
      aria-label="Main navigation"
    >
      <div className="px-2.5 pb-2 lg:pb-4">
        <Logo />
      </div>
      <div className="lg:mb-2">
        <ProjectSwitcher />
      </div>
      <nav aria-label="Sections" className="flex gap-px lg:flex-col">
        <NavLink to="/" end className={({ isActive }) => navItem(isActive)}>
          Runs
        </NavLink>
        <NavLink to="/eval" className={({ isActive }) => navItem(isActive)}>
          Evaluation
        </NavLink>
        <NavLink to="/prompts" className={({ isActive }) => navItem(isActive)}>
          Prompts
        </NavLink>
        <NavLink to="/docs" className={({ isActive }) => navItem(isActive)}>
          Documentation
        </NavLink>
        <NavLink to="/settings" className={({ isActive }) => navItem(isActive)}>
          Server settings
        </NavLink>
      </nav>
      <RecentRuns activeRunId={runId} />
      <div className="ml-auto flex items-center gap-1 lg:ml-0 lg:mt-auto lg:flex-col lg:items-stretch lg:border-t lg:border-border lg:pt-3">
        <button type="button" onClick={() => setOpen(true)} className={cn(navItem(false), "flex-col items-start gap-0 text-left")} aria-label="Model settings">
          <span className="label-quiet">Model</span>
          <span className="max-w-[12rem] truncate text-[13px] text-foreground">
            {provider?.label ?? (settings.activeProvider || "No model")}
            {mainModel && <span className="ml-1.5 font-mono text-xs text-muted-foreground">{mainModel}</span>}
          </span>
        </button>
        <button type="button" onClick={() => setOpen(true)} className={navItem(false)} aria-label="Settings">
          <span className="flex items-center gap-1.5">
            <Settings className="h-3.5 w-3.5" aria-hidden /> Settings
          </span>
        </button>
      </div>
    </aside>
  );
}

/** App frame: side navigation plus the page (UI spec §4, redesign D-064). */
export function AppShell({ runId, children }: { runId?: string; children: ReactNode }) {
  return (
    <div className="min-h-screen lg:flex">
      <Sidebar runId={runId} />
      <div className="min-w-0 flex-1">{children}</div>
      <SettingsDialog />
    </div>
  );
}

/** Page heading used by the top-level pages: breadcrumb, title, optional description and actions. */
export function PageHeader({ crumb, title, description, actions, children }: { crumb?: ReactNode; title: ReactNode; description?: ReactNode; actions?: ReactNode; children?: ReactNode }) {
  return (
    <header className="border-b border-border px-6 pt-5 lg:px-8">
      <div className="flex flex-wrap items-start justify-between gap-4 pb-4">
        <div className="min-w-0">
          {crumb && <div className="label-quiet">{crumb}</div>}
          <h1 className="mt-0.5 text-[22px] font-semibold tracking-tight">{title}</h1>
          {description && <p className="mt-0.5 max-w-3xl text-[13px] text-muted-foreground">{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </header>
  );
}
