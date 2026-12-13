import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { Download, FolderOpen } from "lucide-react";
import { toast } from "sonner";
import { EmptyState } from "@/components/common/Feedback";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { notifyError } from "@/hooks/useAction";
import { useSettings } from "@/hooks/useSettings";
import { evalApi } from "@/lib/api";
import { formatBytes } from "@/lib/format";

// ---- cases (FR-6) ------------------------------------------------------------------------------------

export function CasesTab() {
  const cases = useQuery({ queryKey: ["eval", "cases"], queryFn: evalApi.cases });
  const [open, setOpen] = useState<string>("");
  const [file, setFile] = useState<string>("");
  const detail = useQuery({ queryKey: ["eval", "case", open], queryFn: () => evalApi.case(open), enabled: !!open });
  const preview = useQuery({ queryKey: ["eval", "file", open, file], queryFn: () => evalApi.caseFile(open, file), enabled: !!open && !!file });
  return (
    <div className="grid gap-4 lg:grid-cols-[22rem_1fr]">
      <ul className="space-y-2" aria-label="Cases">
        {(cases.data ?? []).map((c) => (
          <li key={c.id}>
            <button
              className={`w-full rounded-lg border p-3 text-left text-sm ${open === c.id ? "border-primary" : "border-border"}`}
              onClick={() => { setOpen(c.id); setFile(""); }}
            >
              <div className="flex items-center gap-2">
                <span className="font-mono font-semibold">{c.id}</span>
                <Badge variant="outline">{c.kind}</Badge>
                {c.probes_frozen === false && <Badge variant="outline">probes draft</Badge>}
              </div>
              <p className="mt-1">{c.title}</p>
              <p className="mt-1 text-xs text-muted-foreground">Used by: {c.used_by.join(", ") || "–"}</p>
            </button>
          </li>
        ))}
      </ul>
      <div className="space-y-3">
        {!open && <EmptyState>Select a case. Cases are read-only here; changes go through the repository.</EmptyState>}
        {detail.data && (
          <>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h2 className="text-lg font-semibold"><span className="font-mono">{detail.data.id}</span> {detail.data.title}</h2>
                <p className="text-xs text-muted-foreground">
                  {detail.data.kind} · scorers {detail.data.scorers.join(", ") || "–"} · used by {detail.data.used_by.join(", ") || "–"}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {detail.data.kind === "lifecycle" && <OpenAsRunButton caseId={detail.data.id} />}
                <Button size="sm" asChild>
                  <a href={evalApi.caseDownloadUrl(detail.data.id)} download><Download className="mr-1 h-4 w-4" /> Download case {detail.data.id} (zip)</a>
                </Button>
              </div>
            </div>
            {detail.data.purpose && (
              <section aria-label="Purpose">
                <h3 className="text-sm font-semibold">What the case tests</h3>
                <p className="text-sm">{detail.data.purpose}</p>
              </section>
            )}
            <section aria-label="Description">
              <h3 className="text-sm font-semibold">Details</h3>
              <p className="text-sm text-muted-foreground">{detail.data.description}</p>
            </section>
            {detail.data.sources.length > 0 && (
              <section aria-label="Sources">
                <h3 className="text-sm font-semibold">Based on</h3>
                <ul className="list-disc space-y-1 pl-5 text-sm">
                  {detail.data.sources.map((src) => (
                    <li key={src.title}>
                      {src.url ? <a className="underline" href={src.url} target="_blank" rel="noreferrer">{src.title}</a> : src.title}
                      {src.note && <span className="text-muted-foreground"> {src.note}</span>}
                      {src.files.length > 0 && <span className="text-xs text-muted-foreground"> Files: {src.files.join(", ")}.</span>}
                    </li>
                  ))}
                </ul>
              </section>
            )}
            <section aria-label="Files">
              <h3 className="text-sm font-semibold">Documents</h3>
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted-foreground">
                  <tr><th className="py-1">File</th><th>Role</th><th>What it is</th><th className="text-right">Size</th><th /></tr>
                </thead>
                <tbody>
                  {(detail.data.files ?? []).map((f) => (
                    <tr key={f.name} className={`border-t border-border ${file === f.name ? "bg-muted/50" : ""}`}>
                      <td className="py-1 pr-2">
                        <button className="font-mono text-left underline-offset-2 hover:underline" onClick={() => setFile(f.name)} title={`Preview ${f.path}`}>
                          {f.path}{f.dir ? "/" : ""}
                        </button>
                      </td>
                      <td className="pr-2"><Badge variant="outline">{f.role}</Badge></td>
                      <td className="pr-2 text-muted-foreground">{f.note}</td>
                      <td className="whitespace-nowrap pr-2 text-right tabular-nums">{f.size_bytes == null ? "–" : formatBytes(f.size_bytes)}</td>
                      <td className="text-right">
                        <Button size="sm" variant="ghost" asChild>
                          <a href={evalApi.caseDownloadUrl(detail.data.id, f.name)} download aria-label={`Download ${f.path}`} title={`Download ${f.path}${f.dir ? " (zip)" : ""}`}><Download className="h-4 w-4" /></a>
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
            {file && (
              <pre className="max-h-[32rem] overflow-auto rounded-lg border border-border bg-card/60 p-3 text-xs whitespace-pre-wrap">
                {preview.isLoading ? "Loading…" : preview.data}
              </pre>
            )}
          </>
        )}
      </div>
    </div>
  );
}

/** The reference model of a lifecycle case as an ordinary run (validated, approved by the supervisor). */
function OpenAsRunButton({ caseId }: { caseId: string }) {
  const { settings } = useSettings();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const actor = settings.supervisor.trim();
  const open = async () => {
    if (!actor) {
      toast.error("Enter your supervisor name in the settings first: you approve the three gates of the reference run.");
      return;
    }
    setBusy(true);
    try {
      const res = await evalApi.openCaseAsRun(caseId, actor);
      toast.success(`Reference model of ${caseId} opened as a run`);
      navigate(`/runs/${res.run_id}/simulation`);
    } catch (e) {
      notifyError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button
      size="sm"
      variant="outline"
      onClick={open}
      disabled={busy}
      title="Creates a run in the project 'Reference models': language, instance model and simulation config of the reference, each checked by its gate validator and approved in your name, then simulated. The approvals write the stage digests with your configured model."
    >
      <FolderOpen className="mr-1 h-4 w-4" /> {busy ? "Opening…" : "Open as run"}
    </Button>
  );
}
