import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ChevronDown, Cpu, FlaskConical, FolderOpen, MessageSquareText, Plus, Settings } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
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
import { SettingsDialog } from "./SettingsDialog";

export function Logo() {
  return (
    <Link to="/" className="flex items-center gap-2" aria-label="MAL-LLM home">
      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/20 pulse-glow">
        <img src="/helmet-2.svg" alt="" className="h-5 w-5 object-contain" />
      </div>
      <span className="text-lg font-semibold tracking-tight">
        <span className="text-primary">MAL</span>
        <span className="text-muted-foreground">-LLM</span>
      </span>
    </Link>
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
  const label = known ? known.name : current === "none" ? "without project" : "all";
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
        <Button variant="outline" size="sm" className="max-w-[18rem] gap-1" aria-label="Select project">
          <FolderOpen className="h-3.5 w-3.5 text-primary" />
          <span className="text-muted-foreground">Project:</span>
          <span className="truncate">{label}</span>
          <ChevronDown className="h-3.5 w-3.5" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-[70vh] w-80 overflow-auto">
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

/** Header (UI spec §4.1): logo · project switcher · run selector · model indicator · settings. */
export function AppHeader({ runId, runName, extra }: { runId?: string; runName?: string; extra?: ReactNode }) {
  const { settings, provider, mainModel, setOpen } = useSettings();
  const navigate = useNavigate();
  const project = useCurrentProject();
  const { data: runs } = useQuery({ queryKey: ["runs", project], queryFn: () => api.runs(project || undefined) });
  return (
    <header className="sticky top-0 z-30 border-b border-border/50 bg-background/90 backdrop-blur">
      <div className="mx-auto flex max-w-workspace flex-wrap items-center gap-3 px-4 py-3">
        <Logo />
        <ProjectSwitcher />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" size="sm" className="max-w-[18rem] gap-1" aria-label="Select run">
              <span className="text-muted-foreground">Run:</span>
              <span className="truncate">{runId ? runName || runId.slice(0, 8) : "none"}</span>
              <ChevronDown className="h-3.5 w-3.5" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-80">
            <DropdownMenuLabel>Recent runs{project ? " of this project" : ""}</DropdownMenuLabel>
            {(runs ?? []).slice(0, 10).map((r) => (
              <DropdownMenuItem key={r.run_id} onSelect={() => navigate(`/runs/${r.run_id}/dsl`)}>
                <span className="truncate">{r.name || r.intent_preview.split("\n")[0] || r.run_id}</span>
              </DropdownMenuItem>
            ))}
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => navigate("/?new=1")}>
              <Plus className="mr-2 h-4 w-4" /> New run
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => navigate("/")}>All runs</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <Button variant="ghost" size="sm" className="gap-1" asChild>
          <Link to="/eval">
            <FlaskConical className="h-4 w-4" /> Evaluation
          </Link>
        </Button>
        <Button variant="ghost" size="sm" className="gap-1" asChild>
          <Link to="/prompts">
            <MessageSquareText className="h-4 w-4" /> Prompts
          </Link>
        </Button>
        <div className="ml-auto flex items-center gap-2">
          {extra}
          <Button variant="outline" size="sm" className="gap-2" onClick={() => setOpen(true)} aria-label="Model settings">
            <Cpu className="h-4 w-4 text-primary" />
            <span className="hidden sm:inline">{provider?.label ?? (settings.activeProvider || "No model")}</span>
            <span className="hidden max-w-[12rem] truncate font-mono text-xs text-muted-foreground md:inline">{mainModel}</span>
          </Button>
          <Button variant="ghost" size="icon" onClick={() => setOpen(true)} aria-label="Settings">
            <Settings className="h-4 w-4" />
          </Button>
        </div>
      </div>
      <SettingsDialog />
    </header>
  );
}
