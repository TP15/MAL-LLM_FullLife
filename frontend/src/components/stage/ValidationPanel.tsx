import { useQuery } from "@tanstack/react-query";
import { Check, ShieldCheck, X } from "lucide-react";
import { DiagnosticsTable } from "@/components/common/DiagnosticsTable";
import { Banner, EmptyState, SectionTitle } from "@/components/common/Feedback";
import { ElementChip } from "@/components/common/Chips";
import { ValidationChip } from "@/components/common/StatusChip";
import { useWorkspace } from "@/hooks/useWorkspace";
import { api } from "@/lib/api";
import { attributeArtifact } from "@/lib/attribution";
import { formatTime, shortSha } from "@/lib/format";
import type { Diagnostic, LCO, StageId } from "@/lib/types";
import { versions } from "./stageConfig";

const LINE = /line (\d+)/;

export function ValidationPanel({ lco, stage, onLocateLine }: { lco: LCO; stage: StageId; onLocateLine: (line: number) => void }) {
  const ws = useWorkspace();
  const all = versions(lco, stage);
  const latest = all[0];
  if (!latest) return <EmptyState>Validation results appear after the first generation.</EmptyState>;
  const result = latest.validation;

  const locate = (d: Diagnostic) => {
    const line = d.location?.match(LINE);
    if (line) onLocateLine(Number(line[1]));
    else if (d.location?.startsWith("inst:") || /^[A-Z]/.test(d.location ?? "")) ws?.highlightElement(d.location!);
  };

  return (
    <div className="space-y-5">
      <div className="glass-card space-y-2 p-4">
        <SectionTitle actions={<ValidationChip result={result} />}>
          <ShieldCheck className="mr-1 inline h-4 w-4 text-muted-foreground" /> Validation of v{latest.version}
        </SectionTitle>
        {result ? (
          <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
            <dt className="text-muted-foreground">Validator</dt>
            <dd className="font-mono text-xs">
              {result.validator} {result.validator_version}
            </dd>
            <dt className="text-muted-foreground">Checked</dt>
            <dd>{formatTime(result.checked_at)}</dd>
            <dt className="text-muted-foreground">Checked hash = artifact hash</dt>
            <dd className="flex items-center gap-1 font-mono text-xs">
              {result.checked_artifact_sha256 === latest.sha256 ? <Check className="h-3.5 w-3.5 text-ok" aria-label="matches" /> : <X className="h-3.5 w-3.5 text-error" aria-label="differs" />}
              {shortSha(result.checked_artifact_sha256, 16)}
            </dd>
          </dl>
        ) : (
          <p className="text-sm text-muted-foreground">This version has not been validated.</p>
        )}
      </div>

      {stage === "simulation" && <ReachabilityWarnings runId={lco.run_id} />}

      {result && (
        <section className="space-y-2">
          <SectionTitle>Diagnostics</SectionTitle>
          <DiagnosticsTable diagnostics={result.diagnostics} onLocate={locate} groupByCode={stage === "instance"} />
        </section>
      )}

      <section className="space-y-2">
        <SectionTitle>Attempts ({all.length})</SectionTitle>
        <ol className="space-y-1 text-sm">
          {[...all].reverse().map((a) => {
            const who = attributeArtifact(lco, a);
            const errors = a.validation?.diagnostics.filter((d) => d.severity === "error") ?? [];
            return (
              <li key={a.artifact_id} className="flex flex-wrap items-center gap-2 rounded-md border border-border px-3 py-2">
                <span className="font-mono text-xs">v{a.version}</span>
                <ValidationChip result={a.validation} />
                <span className="text-xs text-muted-foreground">
                  {a.created_by === "human" ? "human edit" : `${who.purpose ?? "generation"}${who.attempt && who.attempt > 1 ? ` (attempt ${who.attempt})` : ""}`} · {who.label}
                </span>
                {errors.length > 0 && <span className="w-full text-xs text-error">failed: {errors.slice(0, 3).map((e) => e.code).join(", ")}{errors.length > 3 ? " …" : ""}</span>}
              </li>
            );
          })}
        </ol>
      </section>
    </div>
  );
}

/** Targets the attacker cannot reach at all (mal-toolbox analysis, WP4b) – shown before gate 3. */
function ReachabilityWarnings({ runId }: { runId: string }) {
  const { data, error } = useQuery({ queryKey: ["analysis", runId], queryFn: () => api.analysis(runId), retry: false });
  if (error || !data?.analysis) return null;
  const unreachable = data.analysis.target_findings.filter((t) => !t.reached);
  if (!unreachable.length && !data.analysis.warnings.length) {
    return (
      <Banner tone="info" title="Every target is reachable from the entry points (qualitative mal-toolbox analysis).">
        {data.analysis.reachability.reached_steps} of {data.analysis.reachability.attack_steps_total} attack steps are reachable.
      </Banner>
    );
  }
  return (
    <Banner tone="warn" title="Reachability warnings (mal-toolbox analysis)">
      <ul className="space-y-1">
        {unreachable.map((t) => (
          <li key={t.target}>
            Target <ElementChip name={toInst(t.target)} /> is not reachable from the entry points – the simulation will report P(success) = 0 for it.
          </li>
        ))}
        {data.analysis.warnings.map((w) => (
          <li key={w}>{w}</li>
        ))}
      </ul>
    </Banner>
  );
}

/** toolbox full name "asset:step" -> qualified "inst:asset.step" */
export function toInst(fullName: string): string {
  const i = fullName.indexOf(":");
  return i < 0 ? fullName : `inst:${fullName.slice(0, i)}.${fullName.slice(i + 1)}`;
}
