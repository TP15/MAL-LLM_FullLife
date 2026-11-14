import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Check, Undo2, X } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { CodeView } from "@/components/common/CodeView";
import { DecisionChip, ElementChip } from "@/components/common/Chips";
import { EmptyState, SectionTitle } from "@/components/common/Feedback";
import { SendBackDialog } from "@/components/gate/SendBackDialog";
import { useArtifactContent } from "@/hooks/useRun";
import { useWorkspace } from "@/hooks/useWorkspace";
import { api } from "@/lib/api";
import { decisionsFor } from "@/lib/elements";
import { associationName, parseLanguage } from "@/lib/language";
import type { LCO } from "@/lib/types";
import { cn } from "@/lib/utils";
import { InstanceGraph } from "./InstanceGraph";

export function useInstance(lco: LCO) {
  const versionsCount = lco.artifacts.filter((a) => a.kind === "instance_model").length;
  return useQuery({ queryKey: ["instance", lco.run_id, versionsCount], queryFn: () => api.instance(lco.run_id), retry: false });
}

export function useLanguage(lco: LCO) {
  const json = [...lco.artifacts].filter((a) => a.kind === "mal_json").sort((a, b) => b.version - a.version)[0];
  const { data } = useArtifactContent(lco.run_id, json?.artifact_id);
  return useMemo(() => parseLanguage(data), [data]);
}

/** Stage 2 artifact: assets, links, graph, gap report, coverage, JSON (UI spec §6.2). */
export function InstanceViews({ lco, json, filename }: { lco: LCO; json: string; filename: string }) {
  const { data, error } = useInstance(lco);
  const language = useLanguage(lco);
  const ws = useWorkspace();
  const [typeFilter, setTypeFilter] = useState("all");
  const [selected, setSelected] = useState<string | null>(null);
  if (error) return <EmptyState>No instance model yet.</EmptyState>;
  if (!data) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const { instance: spec, gap_report: gaps } = data;
  const types = [...new Set(spec.assets.map((a) => a.type))].sort();
  const linkCount = (id: string) => spec.links.filter((l) => l.source_id === id || l.target_id === id).length;
  const typeOf = new Map(spec.assets.map((a) => [a.id, a.type]));
  const label = (sourceType: string, field: string) => associationName(language, sourceType, field) ?? field;
  const focus = selected ?? (ws?.highlighted?.startsWith("inst:") ? ws.highlighted.slice(5).split(".")[0] : null);
  const asset = spec.assets.find((a) => a.id === focus);

  return (
    <div className="space-y-4">
      {gaps.gaps.length > 0 && <GapReport lco={lco} gaps={gaps} />}
      <Tabs defaultValue="assets">
        <TabsList className="h-auto flex-wrap">
          <TabsTrigger value="assets">Assets ({spec.assets.length})</TabsTrigger>
          <TabsTrigger value="links">Links ({spec.links.length})</TabsTrigger>
          <TabsTrigger value="graph">Graph</TabsTrigger>
          <TabsTrigger value="gaps">Gap report ({gaps.gaps.length})</TabsTrigger>
          <TabsTrigger value="coverage">Coverage</TabsTrigger>
          <TabsTrigger value="json">JSON</TabsTrigger>
        </TabsList>
        <TabsContent value="assets" className="mt-3 space-y-2">
          <div className="flex items-center gap-2 text-sm">
            <span className="text-muted-foreground">Type</span>
            <Select value={typeFilter} onValueChange={setTypeFilter}>
              <SelectTrigger className="h-8 w-48">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">all types</SelectItem>
                {types.map((t) => (
                  <SelectItem key={t} value={t}>
                    {t}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-sm">
              <thead className="bg-card text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-3 py-2">ID</th>
                  <th className="px-3 py-2">Name</th>
                  <th className="px-3 py-2">Type</th>
                  <th className="px-3 py-2">Source component</th>
                  <th className="px-3 py-2">Defenses</th>
                  <th className="px-3 py-2 text-right">Links</th>
                </tr>
              </thead>
              <tbody>
                {spec.assets
                  .filter((a) => typeFilter === "all" || a.type === typeFilter)
                  .map((a) => (
                    <tr key={a.id} className={cn("border-t border-border", focus === a.id && "bg-primary/5")}>
                      <td className="px-3 py-2">
                        <ElementChip name={`inst:${a.id}`} />
                      </td>
                      <td className="px-3 py-2">{a.name}</td>
                      <td className="px-3 py-2">
                        <ElementChip name={a.type} />
                      </td>
                      <td className="px-3 py-2 font-mono text-xs text-muted-foreground">{a.source_component}</td>
                      <td className="px-3 py-2">
                        <div className="flex flex-wrap gap-1">
                          {a.defenses.map((d) => (
                            <span key={d.name} className={cn("inline-flex items-center gap-1 rounded border px-1.5 text-xs", d.enabled ? "border-ok/40 text-ok" : "border-border text-muted-foreground")}>
                              {d.enabled ? <Check className="h-3 w-3" aria-hidden /> : <X className="h-3 w-3" aria-hidden />}
                              {d.name} {d.enabled ? "on" : "off"}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="px-3 py-2 text-right">{linkCount(a.id)}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </TabsContent>
        <TabsContent value="links" className="mt-3">
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-sm">
              <thead className="bg-card text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-3 py-2">Association</th>
                  <th className="px-3 py-2">From</th>
                  <th className="px-3 py-2">Field</th>
                  <th className="px-3 py-2">To</th>
                </tr>
              </thead>
              <tbody>
                {spec.links.map((l, i) => {
                  const name = associationName(language, typeOf.get(l.source_id) ?? "", l.field);
                  return (
                    <tr key={i} className="border-t border-border">
                      <td className="px-3 py-2">{name ? <ElementChip name={`assoc:${name}`} /> : "–"}</td>
                      <td className="px-3 py-2">
                        <ElementChip name={`inst:${l.source_id}`} />
                      </td>
                      <td className="px-3 py-2 font-mono text-xs">{l.field}</td>
                      <td className="px-3 py-2">
                        <ElementChip name={`inst:${l.target_id}`} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </TabsContent>
        <TabsContent value="graph" className="mt-3">
          <div className="space-y-3">
            <InstanceGraph spec={spec} edgeLabel={label} selected={focus} onSelect={setSelected} />
            <aside className="glass-card space-y-2 p-3 text-sm" aria-live="polite">
              {asset ? (
                <>
                  <p className="font-mono text-primary">inst:{asset.id}</p>
                  <p>{asset.name}</p>
                  <p className="text-muted-foreground">type {asset.type} · component {asset.source_component}</p>
                  <p className="text-xs text-muted-foreground">defenses: {asset.defenses.map((d) => `${d.name}=${d.enabled ? "on" : "off"}`).join(", ") || "–"}</p>
                  <div className="flex flex-wrap gap-1">
                    {decisionsFor(`inst:${asset.id}`, lco.decisions).map((d) => (
                      <DecisionChip key={d.decision_id} id={d.decision_id} />
                    ))}
                  </div>
                </>
              ) : (
                <p className="text-muted-foreground">Click a node to see its attributes and the decisions that mention it.</p>
              )}
            </aside>
          </div>
        </TabsContent>
        <TabsContent value="gaps" className="mt-3">
          {gaps.gaps.length ? <GapReport lco={lco} gaps={gaps} /> : <EmptyState>Every component of the description could be represented.</EmptyState>}
        </TabsContent>
        <TabsContent value="coverage" className="mt-3">
          <Coverage spec={spec} gaps={gaps} />
        </TabsContent>
        <TabsContent value="json" className="mt-3">
          <CodeView value={json} language="json" filename={filename} />
        </TabsContent>
      </Tabs>
    </div>
  );
}

function GapReport({ lco, gaps }: { lco: LCO; gaps: import("@/lib/types").GapReport }) {
  const names = new Map(gaps.inventory.map((c) => [c.component_id, c.name]));
  const [sending, setSending] = useState(false);
  return (
    <section className="space-y-2 rounded-lg border border-warn/40 bg-warn/10 p-4" aria-label="Gap report">
      <SectionTitle
        actions={
          <Button variant="outline" size="sm" onClick={() => setSending(true)}>
            <Undo2 className="mr-1 h-3.5 w-3.5" /> Send gaps to gate 1…
          </Button>
        }
      >
        <AlertTriangle className="mr-1 inline h-4 w-4 text-warn" /> Gap report ({gaps.gaps.length})
      </SectionTitle>
      <p className="text-sm text-foreground/80">
        Gaps are components the language cannot express. Send them to gate 1: the stage-1 copilot extends the language with them (in this run or in a branch run), you approve gate 1 again and regenerate this stage.
      </p>
      <SendBackDialog lco={lco} open={sending} onOpenChange={setSending} />
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-muted-foreground">
          <tr>
            <th className="py-1">Component</th>
            <th className="py-1">Reason</th>
            <th className="py-1">Closest type</th>
          </tr>
        </thead>
        <tbody>
          {gaps.gaps.map((g) => (
            <tr key={g.component} className="border-t border-warn/20 align-top">
              <td className="py-1 pr-2">{names.get(g.component) ?? g.component}</td>
              <td className="py-1 pr-2">{g.reason}</td>
              <td className="py-1">{g.closest_type ?? "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Coverage({ spec, gaps }: { spec: import("@/lib/types").InstanceSpec; gaps: import("@/lib/types").GapReport }) {
  const mapped = new Map<string, string[]>();
  spec.assets.forEach((a) => mapped.set(a.source_component, [...(mapped.get(a.source_component) ?? []), a.id]));
  const gapped = new Set(gaps.gaps.map((g) => g.component));
  if (!gaps.inventory.length) return <EmptyState>No component inventory recorded.</EmptyState>;
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-sm">
        <thead className="bg-card text-left text-xs text-muted-foreground">
          <tr>
            <th className="px-3 py-2">Component (inventory)</th>
            <th className="px-3 py-2">Quote from the description</th>
            <th className="px-3 py-2">Coverage</th>
          </tr>
        </thead>
        <tbody>
          {gaps.inventory.map((c) => {
            const assets = mapped.get(c.component_id);
            return (
              <tr key={c.component_id} className="border-t border-border align-top">
                <td className="px-3 py-2">
                  {c.name} <span className="block font-mono text-xs text-muted-foreground">{c.component_id}</span>
                </td>
                <td className="px-3 py-2 text-xs italic text-muted-foreground">“{c.source_quote}”</td>
                <td className="px-3 py-2">
                  {assets ? (
                    <span className="inline-flex items-center gap-1 text-ok">
                      <Check className="h-3.5 w-3.5" aria-hidden /> mapped to {assets.map((a) => `inst:${a}`).join(", ")}
                    </span>
                  ) : gapped.has(c.component_id) ? (
                    <span className="inline-flex items-center gap-1 text-warn">
                      <AlertTriangle className="h-3.5 w-3.5" aria-hidden /> in gap report
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-error">
                      <X className="h-3.5 w-3.5" aria-hidden /> unmapped (error)
                    </span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
