import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { FileDropzone } from "@/components/common/FileDropzone";
import { notifyError } from "@/hooks/useAction";
import { api, evalApi } from "@/lib/api";
import { rememberUseCase, useCaseRunName, USE_CASE_INPUT } from "@/lib/useCase";
import type { BaseLanguagePreview, EvalCase, Project } from "@/lib/types";

const SELECT = "h-9 rounded-md border border-input bg-background px-2 text-sm";
const NEW_PROJECT = "__new__";

export function NewRunDialog({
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

  // Every opening starts from an empty form: a cancelled or created run never leaves its intent, files,
  // base language or use case behind (a stale use case would be remembered for the next run).
  useEffect(() => {
    if (!open) return;
    setProjectId(defaultProject);
    setNewProject("");
    setName("");
    setIntent("");
    setFiles([]);
    setBaseUrl("");
    setBasePreview(null);
    setUseCase("");
    setLoadedCase(null);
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
                <Input aria-label="Name of the new project" value={newProject} onChange={(e) => setNewProject(e.target.value)} placeholder="Project name" />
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
            <Input id="run-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. demo-webshop" />
          </div>
          <div className="space-y-1">
            <Label htmlFor="run-intent">Intent</Label>
            <Textarea
              id="run-intent"
              value={intent}
              onChange={(e) => setIntent(e.target.value)}
              rows={8}
              placeholder="Describe the threats, the domain and what the language must cover (e.g. paste a CTI report)…"
            />
            <p className="flex items-center gap-1 text-xs text-muted-foreground">
              <Lock className="h-3 w-3" aria-hidden /> The intent cannot be edited later – it is the immutable user intent of the run.
            </p>
          </div>
          <FileDropzone files={files} onChange={setFiles} />
          <details className="rounded-lg border border-border px-3 py-2" open={Boolean(baseUrl)}>
            <summary className="cursor-pointer text-sm font-medium">Advanced: extend an existing MAL language</summary>
            <div className="mt-2 space-y-1">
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
          </details>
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
