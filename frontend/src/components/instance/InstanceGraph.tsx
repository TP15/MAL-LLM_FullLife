import { useEffect, useRef } from "react";
import cytoscape, { type Core } from "cytoscape";
import type { InstanceSpec } from "@/lib/types";

const PALETTE = ["#22c55e", "#38bdf8", "#f59e0b", "#a78bfa", "#f472b6", "#2dd4bf", "#fb7185", "#facc15", "#60a5fa", "#c084fc"];

export function typeColor(type: string, types: string[]): string {
  return PALETTE[types.indexOf(type) % PALETTE.length];
}

interface Props {
  spec: InstanceSpec;
  edgeLabel?: (sourceType: string, field: string) => string;
  selected?: string | null;
  onSelect?: (assetId: string | null) => void;
  /** assets (and edges between consecutive assets) to emphasise, e.g. an attack path */
  path?: string[];
  height?: number;
}

/** Instance model as a graph: nodes coloured by asset type, edges labelled by association (§6.2). */
export function InstanceGraph({ spec, edgeLabel, selected, onSelect, path, height = 460 }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const cy = useRef<Core | null>(null);
  const types = [...new Set(spec.assets.map((a) => a.type))].sort();

  useEffect(() => {
    if (!container.current) return;
    const typeOf = new Map(spec.assets.map((a) => [a.id, a.type]));
    cy.current = cytoscape({
      container: container.current,
      elements: [
        ...spec.assets.map((a) => ({ data: { id: a.id, label: `${a.id}\n${a.type}`, color: typeColor(a.type, types) } })),
        ...spec.links
          .filter((l) => typeOf.has(l.source_id) && typeOf.has(l.target_id))
          .map((l, i) => ({
            data: {
              id: `e${i}`,
              source: l.source_id,
              target: l.target_id,
              label: edgeLabel ? edgeLabel(typeOf.get(l.source_id)!, l.field) : l.field,
            },
          })),
      ],
      style: [
        {
          selector: "node",
          style: {
            label: "data(label)",
            "background-color": "data(color)",
            color: "#e5e5e5",
            "font-size": 11,
            "text-wrap": "wrap",
            "text-valign": "bottom",
            "text-margin-y": 4,
            width: 26,
            height: 26,
            "border-width": 2,
            "border-color": "#111",
          },
        },
        {
          selector: "edge",
          style: {
            label: "data(label)",
            width: 1.5,
            "line-color": "#525252",
            "target-arrow-color": "#525252",
            "target-arrow-shape": "triangle",
            "curve-style": "bezier",
            "font-size": 8,
            color: "#a3a3a3",
            "text-rotation": "autorotate",
            "text-background-color": "#111",
            "text-background-opacity": 0.8,
            "text-background-padding": "1px",
          },
        },
        { selector: "node:selected", style: { "border-color": "#ffffff", "border-width": 3 } },
        { selector: ".on-path", style: { "border-color": "#ef4444", "border-width": 4 } },
        { selector: "edge.on-path", style: { "line-color": "#ef4444", "target-arrow-color": "#ef4444", width: 3 } },
        { selector: ".faded", style: { opacity: 0.25 } },
      ],
      layout: {
        name: "cose",
        animate: false,
        padding: 30,
        nodeDimensionsIncludeLabels: true,
        nodeRepulsion: () => 120_000,
        idealEdgeLength: () => 90,
        edgeElasticity: () => 80,
        gravity: 0.6,
        numIter: 2500,
        componentSpacing: 120,
      } as cytoscape.LayoutOptions,
      wheelSensitivity: 0.3,
    });
    cy.current.on("tap", "node", (e) => onSelect?.(e.target.id()));
    cy.current.on("tap", (e) => e.target === cy.current && onSelect?.(null));
    return () => cy.current?.destroy();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(spec)]);

  useEffect(() => {
    const g = cy.current;
    if (!g) return;
    g.$(":selected").unselect();
    if (selected) g.$id(selected).select();
  }, [selected]);

  useEffect(() => {
    const g = cy.current;
    if (!g) return;
    g.elements().removeClass("on-path faded");
    if (!path?.length) return;
    const onPath = new Set(path);
    g.nodes().forEach((n) => {
      n.addClass(onPath.has(n.id()) ? "on-path" : "faded");
    });
    g.edges().forEach((e) => {
      const s = path.indexOf(e.source().id());
      const t = path.indexOf(e.target().id());
      e.addClass(s >= 0 && t >= 0 && Math.abs(s - t) <= 1 ? "on-path" : "faded");
    });
  }, [path]);

  return (
    <div className="space-y-2">
      <div ref={container} style={{ height }} className="rounded-lg border border-border bg-card" role="img" aria-label="Instance model graph" />
      <ul className="flex flex-wrap gap-3 text-xs text-muted-foreground" aria-label="Legend">
        {types.map((t) => (
          <li key={t} className="flex items-center gap-1">
            <span className="h-3 w-3 rounded-full" style={{ background: typeColor(t, types) }} aria-hidden /> {t}
          </li>
        ))}
      </ul>
    </div>
  );
}
