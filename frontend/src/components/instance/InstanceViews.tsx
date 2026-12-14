import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Check, Undo2, X } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { CodeView } from "@/components/common/CodeView";
import { DecisionChip, ElementChip } from "@/components/common/Chips";
import { EmptyState } from "@/components/common/Feedback";
import { SendBackDialog } from "@/components/gate/SendBackDialog";
import { useArtifactContent } from "@/hooks/useRun";
import { useWorkspace } from "@/hooks/useWorkspace";
import { api } from "@/lib/api";
import { decisionsFor } from "@/lib/elements";
import { associationName, parseLanguage, type MalModel } from "@/lib/language";
import { AssetSteps } from "@/components/language/AssetSteps";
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
  const [tab, setTab] = useState("assets");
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
      {gaps.gaps.length > 0 && tab !== "coverage" && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warn/30 bg-warn/[0.07] px-4 py-2.5 text-[13.5px]">
          <span className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-warn" aria-hidden />
            {gaps.gaps.length} component{gaps.gaps.length === 1 ? "" : "s"} of the description cannot be expressed with the language.
          </span>
          <Button variant="outline" size="sm" onClick={() => setTab("coverage")}>
            Review coverage and gaps
          </Button>
        </div>
      )}
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="flex-wrap">
          <TabsTrigger value="assets">Assets ({spec.assets.length})</TabsTrigger>
          <TabsTrigger value="links">Links ({spec.links.length})</TabsTrigger>
          <TabsTrigger value="graph">Graph</TabsTrigger>
          <TabsTrigger value="coverage">
            Coverage and gaps
            {gaps.gaps.length > 0 && <span className="rounded bg-warn/10 px-1.5 text-xs font-medium leading-5 text-warn">{gaps.gaps.length}</span>}
          </TabsTrigger>
          <TabsTrigger value="json">JSON</TabsTrigger>
        </TabsList>
        <TabsContent value="assets" className="mt-4 grid gap-5 2xl:grid-cols-[minmax(0,1fr)_380px]">
          <div className="min-w-0 space-y-2">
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
                    <tr
                      key={a.id}
                      onClick={() => setSelected(a.id)}
                      className={cn("cursor-pointer border-t border-border hover:bg-surface-hover", focus === a.id && "bg-primary/[0.08]")}
                      aria-selected={focus === a.id}
                    >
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
          <p className="text-xs text-muted-foreground">Click an asset to see the attack steps and defenses its type offers.</p>
          </div>
          <AssetDetail lco={lco} language={language} asset={asset ?? null} />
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
        <TabsContent value="graph" className="mt-4 grid gap-5 2xl:grid-cols-[minmax(0,1fr)_380px]">
          <div className="min-w-0">
            <InstanceGraph spec={spec} edgeLabel={label} selected={focus} onSelect={setSelected} />
          </div>
          <AssetDetail lco={lco} language={language} asset={asset ?? null} />
        </TabsContent>
        <TabsContent value="coverage" className="mt-4" aria-label="Coverage and gaps">
          <Coverage lco={lco} spec={spec} gaps={gaps} />
        </TabsContent>
        <TabsContent value="json" className="mt-3">
          <CodeView value={json} language="json" filename={filename} />
        </TabsContent>
      </Tabs>
    </div>
  );
}

/** One asset of the instance model: type, defenses, decisions and the attack steps its type offers. */
function AssetDetail({ lco, language, asset }: { lco: LCO; language: MalModel | null; asset: import("@/lib/types").AssetSpec | null }) {
  return (
    <aside className="h-fit space-y-3 rounded-lg border border-border bg-card p-4 2xl:sticky 2xl:top-4" aria-live="polite" aria-label="Asset details">
      {asset ? (
        <>
          <div>
            <h4 className="font-mono text-[15px] font-semibold">inst:{asset.id}</h4>
            <p className="text-[13px]">{asset.name}</p>
            <p className="text-xs text-muted-foreground">
              type <span className="font-mono">{asset.type}</span> · component <span className="font-mono">{asset.source_component}</span>
            </p>
          </div>
          {decisionsFor(`inst:${asset.id}`, lco.decisions).length > 0 && (
            <div className="flex flex-wrap items-center gap-1">
              <span className="label-quiet mr-1">Decisions</span>
              {decisionsFor(`inst:${asset.id}`, lco.decisions).map((d) => (
                <DecisionChip key={d.decision_id} id={d.decision_id} />
              ))}
            </div>
          )}
          <AssetSteps model={language} type={asset.type} defenses={asset.defenses} />
        </>
      ) : (
        <p className="text-[13px] text-muted-foreground">Select an asset to see its attack steps, its defenses (on/off in this model) and the decisions that mention it.</p>
      )}
    </aside>
  );
}

/**
 * Coverage and gap report in one view (D-064): every component of the description, what it became in
 * the model, and for gaps why the language cannot express it and which type comes closest.
 */
function Coverage({ lco, spec, gaps }: { lco: LCO; spec: import("@/lib/types").InstanceSpec; gaps: import("@/lib/types").GapReport }) {
  const [sending, setSending] = useState(false);
  const mapped = new Map<string, string[]>();
  spec.assets.forEach((a) => mapped.set(a.source_component, [...(mapped.get(a.source_component) ?? []), a.id]));
  const gapOf = new Map(gaps.gaps.map((g) => [g.component, g]));
  const inventory = gaps.inventory;
  const known = new Set(inventory.map((c) => c.component_id));
  // gaps whose component is missing from the inventory still have to show up
  const orphanGaps = gaps.gaps.filter((g) => !known.has(g.component));
  const covered = inventory.filter((c) => mapped.has(c.component_id)).length;
  const unmapped = inventory.filter((c) => !mapped.has(c.component_id) && !gapOf.has(c.component_id)).length;
  if (!inventory.length && !gaps.gaps.length) return <EmptyState>No component inventory recorded.</EmptyState>;
  return (
    <section className="space-y-4" aria-label="Gap report">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <p className="text-[13.5px]">
            <strong className="font-semibold">{covered}</strong> of {inventory.length} components are in the model
            {gaps.gaps.length > 0 && (
              <>
                , <strong className="font-semibold text-warn">{gaps.gaps.length}</strong> cannot be expressed with the language
              </>
            )}
            {unmapped > 0 && (
              <>
                , <strong className="font-semibold text-error">{unmapped}</strong> are missing
              </>
            )}
            .
          </p>
          {gaps.gaps.length > 0 && (
            <p className="max-w-3xl text-xs text-muted-foreground">
              Send the gaps to gate 1: the stage-1 copilot extends the language with them (in this run or in a branch run), you approve gate 1 again and regenerate this stage.
            </p>
          )}
        </div>
        {gaps.gaps.length > 0 && (
          <Button variant="outline" size="sm" onClick={() => setSending(true)}>
            <Undo2 className="h-3.5 w-3.5" /> Send gaps to gate 1…
          </Button>
        )}
      </div>
      <SendBackDialog lco={lco} open={sending} onOpenChange={setSending} />
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-[13.5px]">
          <thead className="text-left text-xs text-muted-foreground">
            <tr className="border-b border-border">
              <th scope="col" className="w-[24%] px-3 py-2 font-medium">Component</th>
              <th scope="col" className="w-[32%] px-3 py-2 font-medium">Quote from the description</th>
              <th scope="col" className="px-3 py-2 font-medium">In the model</th>
            </tr>
          </thead>
          <tbody>
            {[...inventory.map((c) => ({ id: c.component_id, name: c.name, quote: c.source_quote })), ...orphanGaps.map((g) => ({ id: g.component, name: g.component, quote: "" }))].map((c) => {
              const assets = mapped.get(c.id);
              const gap = gapOf.get(c.id);
              return (
                <tr key={c.id} className="border-b border-border align-top last:border-b-0">
                  <td className="px-3 py-2.5">
                    {c.name} <span className="block font-mono text-xs text-muted-foreground">{c.id}</span>
                  </td>
                  <td className="px-3 py-2.5 text-xs italic text-muted-foreground">{c.quote ? `“${c.quote}”` : "–"}</td>
                  <td className="px-3 py-2.5">
                    {assets ? (
                      <span className="flex flex-wrap items-center gap-1.5">
                        <span className="inline-flex items-center gap-1 rounded bg-ok/10 px-1.5 text-xs font-medium leading-5 text-ok">
                          <Check className="h-3 w-3" aria-hidden /> Mapped
                        </span>
                        {assets.map((a) => (
                          <ElementChip key={a} name={`inst:${a}`} />
                        ))}
                      </span>
                    ) : gap ? (
                      <span className="space-y-1">
                        <span className="inline-flex items-center gap-1 rounded bg-warn/10 px-1.5 text-xs font-medium leading-5 text-warn">
                          <AlertTriangle className="h-3 w-3" aria-hidden /> Gap
                        </span>
                        <span className="block text-[13px]">{gap.reason}</span>
                        <span className="block text-xs text-muted-foreground">closest type: {gap.closest_type ? <span className="font-mono">{gap.closest_type}</span> : "none"}</span>
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded bg-error/10 px-1.5 text-xs font-medium leading-5 text-error">
                        <X className="h-3 w-3" aria-hidden /> Missing (error)
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
