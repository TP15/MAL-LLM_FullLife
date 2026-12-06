import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { ChevronDown, Cpu, FlaskConical, MessageSquareText, Plus, Settings } from "lucide-react";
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

/** Header (UI spec §4.1): logo · run selector · model indicator · settings. */
export function AppHeader({ runId, runName, extra }: { runId?: string; runName?: string; extra?: ReactNode }) {
  const { settings, provider, mainModel, setOpen } = useSettings();
  const navigate = useNavigate();
  const { data: runs } = useQuery({ queryKey: ["runs"], queryFn: () => api.runs() });
  return (
    <header className="sticky top-0 z-30 border-b border-border/50 bg-background/90 backdrop-blur">
      <div className="mx-auto flex max-w-workspace flex-wrap items-center gap-3 px-4 py-3">
        <Logo />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" size="sm" className="max-w-[18rem] gap-1" aria-label="Select run">
              <span className="text-muted-foreground">Run:</span>
              <span className="truncate">{runId ? runName || runId.slice(0, 8) : "none"}</span>
              <ChevronDown className="h-3.5 w-3.5" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-80">
            <DropdownMenuLabel>Recent runs</DropdownMenuLabel>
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
