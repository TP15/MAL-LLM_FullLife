import { useEffect, useRef } from "react";
import cytoscape, { type Core } from "cytoscape";
import { graphColors } from "@/lib/graphTheme";
import { useTheme } from "@/lib/theme";
import type { NodeView } from "@/lib/attackers";
import type { InstanceSpec } from "@/lib/types";


interface Props {
  spec: InstanceSpec;
  edgeLabel?: (sourceType: string, field: string) => string;
  selected?: string | null;
  onSelect?: (assetId: string | null) => void;
  /** assets (and edges between consecutive assets) to emphasise, e.g. an attack path */
  path?: string[];
  /** per-asset state and a short note under the label (attacker view) */
  states?: Record<string, NodeView>;
  /** asset-to-asset moves to draw as attacker movement */
  moves?: [string, string][];
  height?: number;
  label?: string;
}

/**
 * Instance model as a graph (§6.2, restyled D-064): neutral nodes labelled with id and type, edges
 * labelled by association. Colour is kept for attack state only (stage 3), never for asset types.
 */
export function InstanceGraph({ spec, edgeLabel, selected, onSelect, path, states, moves, height = 460, label = "Instance model graph" }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const cy = useRef<Core | null>(null);
  const { theme } = useTheme();

  useEffect(() => {
    if (!container.current) return;
    const c = graphColors();
    const typeOf = new Map(spec.assets.map((a) => [a.id, a.type]));
    cy.current = cytoscape({
      container: container.current,
      elements: [
        ...spec.assets.map((a) => ({ data: { id: a.id, base: `${a.id}\n${a.type}`, label: `${a.id}\n${a.type}` } })),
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
            shape: "round-rectangle",
            "background-color": c.node,
            "border-width": 1,
            "border-color": c.nodeBorder,
            color: c.text,
            "font-family": "IBM Plex Sans, system-ui, sans-serif",
            "font-size": 11,
            "text-wrap": "wrap",
            "text-valign": "center",
            "text-halign": "center",
            width: "label",
            height: "label",
            padding: "8px",
          },
        },
        {
          selector: "edge",
          style: {
            label: "data(label)",
            width: 1.2,
            "line-color": c.line,
            "curve-style": "bezier",
            "font-size": 9,
            color: c.muted,
            "text-rotation": "autorotate",
            "text-background-color": c.ground,
            "text-background-opacity": 1,
            "text-background-padding": "2px",
          },
        },
        { selector: "node:selected", style: { "border-color": c.accent, "border-width": 2, "background-color": c.accentSoft } },
        { selector: ".on-path", style: { "border-color": c.danger, "border-width": 2 } },
        { selector: "edge.on-path", style: { "line-color": c.danger, width: 2.5 } },
        { selector: ".faded", style: { opacity: 0.25 } },
        { selector: "node.st-entry", style: { "border-color": c.danger, "border-width": 2, "border-style": "dashed" } },
        { selector: "node.st-reached", style: { "background-color": c.dangerSoft, "border-color": c.danger } },
        { selector: "node.st-current", style: { "background-color": c.danger, "border-color": c.danger, color: "#fff", "border-width": 2 } },
        { selector: "node.st-target", style: { "border-color": c.lineStrong, "border-width": 2 } },
        { selector: "node.st-target-reached", style: { "border-color": c.danger, "border-width": 3, "background-color": c.dangerSoft } },
        { selector: "node.is-target", style: { shape: "octagon" } },
        { selector: "node.is-entry", style: { "border-style": "dashed", "border-width": 2 } },
        {
          selector: "edge.move",
          style: { "line-color": c.danger, "target-arrow-color": c.danger, "target-arrow-shape": "triangle", width: 2.5, "line-style": "solid", label: "" },
        },
      ],
      layout: {
        name: "cose",
        animate: false,
        padding: 30,
        nodeDimensionsIncludeLabels: true,
        nodeRepulsion: () => 140_000,
        idealEdgeLength: () => 100,
        edgeElasticity: () => 80,
        gravity: 0.6,
        numIter: 2500,
        componentSpacing: 110,
        randomize: false,
        // lay out in the container's aspect ratio, so wide containers do not get a tall, tiny graph
        boundingBox: { x1: 0, y1: 0, w: Math.max(container.current.clientWidth, 300), h: height },
      } as cytoscape.LayoutOptions,
      wheelSensitivity: 0.3,
      minZoom: 0.3,
      maxZoom: 2.5,
    });
    const g = cy.current;
    g.fit(undefined, 28);
    const observer = new ResizeObserver(() => {
      g.resize();
      g.fit(undefined, 28);
    });
    observer.observe(container.current);
    g.on("tap", "node", (e) => onSelect?.(e.target.id()));
    g.on("tap", (e) => e.target === g && onSelect?.(null));
    return () => {
      observer.disconnect();
      g.destroy();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(spec), theme]);

  useEffect(() => {
    const g = cy.current;
    if (!g) return;
    g.$(":selected").unselect();
    if (selected) g.$id(selected).select();
  }, [selected, theme]);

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
  }, [path, theme]);

  // attacker view: node states and movement edges (added on top of the model's links)
  useEffect(() => {
    const g = cy.current;
    if (!g) return;
    g.nodes().forEach((n) => {
      n.removeClass("st-entry st-reached st-current st-target st-target-reached is-entry is-target");
      const s = states?.[n.id()];
      if (s) n.addClass(`st-${s.state}${s.entry ? " is-entry" : ""}${s.target ? " is-target" : ""}`);
      n.data("label", s?.note ? `${n.data("base")}\n${s.note}` : n.data("base"));
    });
    g.edges(".move").remove();
    (moves ?? []).forEach(([from, to], i) => {
      if (from !== to && g.$id(from).nonempty() && g.$id(to).nonempty()) g.add({ group: "edges", data: { id: `move${i}`, source: from, target: to }, classes: "move" });
    });
  }, [states, moves, theme]);

  return <div ref={container} style={{ height }} className="rounded-lg border border-border bg-card" role="img" aria-label={label} />;
}
