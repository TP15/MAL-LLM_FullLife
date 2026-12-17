import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { AppShell, PageHeader } from "@/components/layout/AppHeader";
import { ExperimentForm } from "@/components/eval/ExperimentForm";
import { SELECT } from "@/components/eval/shared";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { notifyError } from "@/hooks/useAction";
import { useCurrentProject } from "@/hooks/useProject";
import { useSettings } from "@/hooks/useSettings";
import { api, evalApi, evalKeyHeaders } from "@/lib/api";
import { evalLink } from "@/lib/evalContext";

/**
 * New experiment from a template (FR-13, D-075). After a successful create the experiment page opens,
 * where the dry run is the next step.
 */
export default function EvalNewPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const client = useQueryClient();
  const { settings } = useSettings();
  const keyHeaders = evalKeyHeaders(settings.providers);
  const stored = useCurrentProject();
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const project = projects.data?.projects.find((p) => p.project_id === stored) ?? null;
  const templates = useQuery({ queryKey: ["eval", "templates"], queryFn: evalApi.templates });
  const providers = useQuery({ queryKey: ["eval", "providers", Object.keys(keyHeaders).join()], queryFn: () => evalApi.providers(keyHeaders) });
  const template = params.get("template") ?? "A-SYN";
  const [expId, setExpId] = useState("");
  const tpl = templates.data?.find((t) => t.id === template);

  const create = async (overrides: Record<string, unknown>) => {
    try {
      const created = await evalApi.create(template, expId.trim() || null, overrides, project?.project_id ?? null);
      toast.success(`Experiment ${created.id} created`);
      await client.invalidateQueries({ queryKey: ["eval"] });
      navigate(evalLink(created.id));
    } catch (error) {
      notifyError(error);
    }
  };

  return (
    <AppShell>
      <PageHeader
        crumb={<><Link className="hover:underline" to="/eval">Evaluation</Link> / New experiment</>}
        title="New experiment"
        description="Start from a template of the paper's questions and adjust its factors. Nothing runs until you start it on the experiment page."
      />
      <div className="mx-auto grid max-w-workspace gap-8 px-6 py-6 lg:grid-cols-[minmax(0,1fr)_20rem] lg:px-8">
        <section className="min-w-0 space-y-4" aria-label="Create experiment">
          <div className="flex flex-wrap items-end gap-4">
            <div className="flex flex-col gap-1">
              <Label htmlFor="eval-template">Template</Label>
              <select id="eval-template" className={SELECT} value={template} onChange={(e) => setParams({ template: e.target.value }, { replace: true })}>
                {(templates.data ?? []).map((t) => <option key={t.id} value={t.id}>{t.id} – {t.title}</option>)}
              </select>
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor="eval-id">Experiment ID</Label>
              <Input id="eval-id" placeholder={`default ${template}`} value={expId} onChange={(e) => setExpId(e.target.value)} className="w-56" />
            </div>
          </div>
          {tpl && (
            <p className="max-w-3xl text-sm text-muted-foreground">
              {tpl.question} Cases {tpl.cases.join(", ") || "–"}; {tpl.repetitions} repetitions; scorers {tpl.scorers.join(", ")}; judges {tpl.judges.join(", ") || "none"}.
            </p>
          )}
          {tpl && <ExperimentForm key={tpl.id} tpl={tpl} providers={providers.data ?? {}} onCreate={create} />}
        </section>
        <aside className="space-y-4 self-start text-sm">
          <div className="space-y-1 rounded-lg border border-border bg-card p-4">
            <h2 className="font-semibold">Where the runs go</h2>
            <p className="text-muted-foreground">
              {project ? <>Into project <strong className="text-foreground">{project.name}</strong>.</> : <>Into a new project <span className="font-mono">eval-{expId.trim() || template}</span>. Choose a project in the sidebar to collect them there.</>}
            </p>
          </div>
          <div className="space-y-2 rounded-lg border border-border bg-card p-4">
            <h2 className="font-semibold">Providers</h2>
            <div className="flex flex-wrap gap-2">
              {Object.entries(providers.data ?? {}).map(([p, ok]) => (
                <Badge key={p} variant={ok ? "default" : "outline"}>{p}: {ok ? "ready" : "no key"}</Badge>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">Keys from the settings are sent with each start; the server never stores them.</p>
          </div>
        </aside>
      </div>
    </AppShell>
  );
}
