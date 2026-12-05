import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Download, FolderOpen, Lock, Plus, Upload } from "lucide-react";
import { toast } from "sonner";
import { AppHeader } from "@/components/layout/AppHeader";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { StageStatusChip } from "@/components/common/StatusChip";
import { Banner, EmptyState } from "@/components/common/Feedback";
import { FileDropzone } from "@/components/common/FileDropzone";
import { notifyError } from "@/hooks/useAction";
import { api, ApiError } from "@/lib/api";
import { formatNumber, formatTime } from "@/lib/format";
import { STAGE_LABEL, STAGE_NUMBER, STAGES } from "@/lib/types";
import type { BaseLanguagePreview } from "@/lib/types";

/** Runs list (UI spec §4.3). */
export default function RunsPage() {
  const { data: runs, isLoading, error } = useQuery({ queryKey: ["runs"], queryFn: api.runs });
  const [params, setParams] = useSearchParams();
  const [open, setOpen] = useState(params.get("new") === "1");
  const navigate = useNavigate();
  const client = useQueryClient();
  const importInput = useRef<HTMLInputElement>(null);

  useEffect(() => setOpen(params.get("new") === "1"), [params]);

  const importRun = async (file: File | undefined) => {
    if (!file) return;
    try {
      const { run_id } = await api.importRun(file);
      await client.invalidateQueries({ queryKey: ["runs"] });
      toast.success("Run imported");
      navigate(`/runs/${run_id}/dsl`);
    } catch (error) {
      notifyError(error);
    }
  };

  return (
    <div className="min-h-screen">
      <AppHeader />
      <main className="mx-auto max-w-workspace space-y-6 px-4 py-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold">Runs</h1>
            <p className="text-sm text-muted-foreground">
              Each run walks from a threat description to a MAL language, an instance model and a simulation report – with a human gate between stages.
            </p>
          </div>
          <div className="flex gap-2">
            <Button variant="outline" asChild>
              <Link to="/classic">Classic mode</Link>
            </Button>
            <Button variant="outline" onClick={() => importInput.current?.click()}>
              <Upload className="mr-2 h-4 w-4" /> Import
            </Button>
            <input ref={importInput} type="file" accept=".json,application/json" className="hidden" onChange={(e) => importRun(e.target.files?.[0])} />
            <Button className="glow-button" onClick={() => setParams({ new: "1" })}>
              <Plus className="mr-2 h-4 w-4" /> New run
            </Button>
          </div>
        </div>
        {isLoading ? (
          <p className="text-muted-foreground">Loading runs…</p>
        ) : error ? (
          <Banner tone="error" title="The runs could not be loaded.">
            {error instanceof ApiError ? `${error.code}: ${error.message}` : String(error)}
          </Banner>
        ) : !runs?.length ? (
          <EmptyState>No runs yet. Start with "New run": describe the threat landscape you want to model.</EmptyState>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-border">
            <table className="w-full text-sm">
              <thead className="bg-card text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2">Run</th>
                  <th className="px-4 py-2">Created</th>
                  <th className="px-4 py-2">Intent</th>
                  <th className="px-4 py-2">Stages</th>
                  <th className="px-4 py-2 text-right">Tokens</th>
                  <th className="px-4 py-2">Last activity</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.run_id} className="border-t border-border hover:bg-surface-hover">
                    <td className="px-4 py-2">
                      <Link to={`/runs/${r.run_id}/dsl`} className="font-medium hover:text-primary">
                        {r.name || r.run_id.slice(0, 8)}
                      </Link>
                      {r.forked_from && (
                        <span className="block text-xs text-muted-foreground">
                          branch of{" "}
                          <Link to={`/runs/${r.forked_from.run_id}/dsl`} className="hover:text-primary">
                            {r.forked_from.run_name || r.forked_from.run_id.slice(0, 8)}
                          </Link>{" "}
                          (stage {r.forked_from.stage})
                        </span>
                      )}
                      {r.eval_tag && (
                        <span className="block text-xs text-muted-foreground" title={`unit ${r.eval_tag.unit_id}`}>
                          evaluation: {r.eval_tag.experiment_id}
                        </span>
                      )}
                    </td>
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
        )}
      </main>
      <NewRunDialog open={open} onOpenChange={(v) => (v ? setParams({ new: "1" }) : setParams({}))} />
    </div>
  );
}

function NewRunDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const [name, setName] = useState("");
  const [intent, setIntent] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [baseUrl, setBaseUrl] = useState("");
  const [basePreview, setBasePreview] = useState<BaseLanguagePreview | null>(null);
  const [checking, setChecking] = useState(false);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const client = useQueryClient();

  const create = async () => {
    setBusy(true);
    try {
      const { run_id } = await api.createRun(name.trim(), intent, files, baseUrl);
      await client.invalidateQueries({ queryKey: ["runs"] });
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
          <Button onClick={create} disabled={busy || !intent.trim()}>
            {busy ? "Creating…" : "Create run"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
