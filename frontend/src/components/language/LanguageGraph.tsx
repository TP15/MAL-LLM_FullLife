import { useEffect, useMemo, useRef, useState } from "react";
import cytoscape, { type Core } from "cytoscape";
import { graphColors } from "@/lib/graphTheme";
import { assets, attackFlow, lineage, stepsOf, type MalModel } from "@/lib/language";
import { useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";
import { AssetSteps } from "./AssetSteps";

type Mode = "associations" | "flow";

/**
 * Stage 1 language as a graph (D-064): asset types grouped by category, either joined by their
 * associations or by where their attack steps lead. Clicking a type lists its attack steps.
 */
export function LanguageGraph({ model }: { model: MalModel }) {
  const container = useRef<HTMLDivElement>(null);
  const cy = useRef<Core | null>(null);
  const { theme } = useTheme();
  const [mode, setMode] = useState<Mode>("associations");
  const [selected, setSelected] = useState<string | null>(null);
  const types = useMemo(() => assets(model), [model]);
  const known = useMemo(() => new Set(types.map((a) => a.name)), [types]);
  const flow = useMemo(() => attackFlow(model), [model]);
  // parents from a base language are not in this file: shown as outlined placeholders
  const external = useMemo(() => [...new Set(types.map((a) => a.extends).filter((e): e is string => !!e && !known.has(e)))], [types, known]);

  useEffect(() => {
    if (!container.current) return;
    const c = graphColors();
    const categories = model.categories.filter((cat) => cat.assets.length);
    cy.current = cytoscape({
      container: container.current,
      elements: [
        ...categories.map((cat) => ({ data: { id: `cat:${cat.name}`, label: cat.name }, classes: "category" })),
        ...model.categories.flatMap((cat) =>
          cat.assets.map((a) => ({
            data: { id: a.name, parent: `cat:${cat.name}`, label: `${a.name}\n${stepsOf(model, a.name).length} step${stepsOf(model, a.name).length === 1 ? "" : "s"}` },
            classes: a.is_abstract ? "abstract" : "",
          })),
        ),
        ...external.map((name) => ({ data: { id: name, label: `${name}\nbase language` }, classes: "external" })),
        ...model.associations
          .filter((a) => known.has(a.left_asset) || external.includes(a.left_asset))
          .filter((a) => known.has(a.right_asset) || external.includes(a.right_asset))
          .map((a, i) => ({ data: { id: `assoc${i}`, source: a.left_asset, target: a.right_asset, label: a.name }, classes: "assoc" })),
        ...types
          .filter((a) => a.extends && (known.has(a.extends) || external.includes(a.extends)))
          .map((a) => ({ data: { id: `ext:${a.name}`, source: a.name, target: a.extends!, label: "extends" }, classes: "extends" })),
        ...flow.map((f, i) => ({ data: { id: `flow${i}`, source: f.source, target: f.target, label: `${f.steps.length} step${f.steps.length === 1 ? "" : "s"}` }, classes: "flow" })),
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
            padding: "9px",
          },
        },
        { selector: "node.abstract", style: { "border-style": "dashed" } },
        { selector: "node.external", style: { "background-opacity": 0, "border-style": "dotted", color: c.muted } },
        {
          selector: "node.category",
          style: {
            "background-color": c.group,
            "border-color": c.groupBorder,
            "border-width": 1,
            label: "data(label)",
            "text-valign": "top",
            "text-halign": "center",
            "text-margin-y": -4,
            color: c.muted,
            "font-size": 10,
            "font-weight": 500,
            padding: "14px",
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
        { selector: "edge.extends", style: { "line-style": "dashed", "target-arrow-shape": "triangle-backcurve", "target-arrow-fill": "hollow", "target-arrow-color": c.line, label: "" } },
        { selector: "edge.flow", style: { "target-arrow-shape": "triangle", "target-arrow-color": c.danger, "line-color": c.danger, width: 1.5, color: c.danger } },
        { selector: ".hidden", style: { display: "none" } },
        { selector: "node:selected", style: { "border-color": c.accent, "border-width": 2, "background-color": c.accentSoft } },
        { selector: ".dim", style: { opacity: 0.25 } },
      ],
      layout: {
        name: "cose",
        animate: false,
        padding: 24,
        nodeDimensionsIncludeLabels: true,
        nodeRepulsion: () => 600_000,
        nodeOverlap: 60,
        idealEdgeLength: () => 140,
        gravity: 0.35,
        numIter: 5000,
        componentSpacing: 90,
        nestingFactor: 0.9,
        randomize: false,
        // lay out in the container's aspect ratio (a wide panel otherwise gets a tall, tiny graph)
        boundingBox: { x1: 0, y1: 0, w: Math.max(container.current.clientWidth, 300), h: 520 },
      } as cytoscape.LayoutOptions,
      wheelSensitivity: 0.3,
      minZoom: 0.3,
      maxZoom: 2.5,
    });
    const g = cy.current;
    const fit = () => g.fit(undefined, 28);
    fit();
    const observer = new ResizeObserver(() => {
      g.resize();
      fit();
    });
    observer.observe(container.current);
    cy.current.on("tap", "node", (e) => {
      const id: string = e.target.id();
      if (!id.startsWith("cat:")) setSelected(id);
    });
    cy.current.on("tap", (e) => e.target === cy.current && setSelected(null));
    return () => {
      observer.disconnect();
      g.destroy();
    };
  }, [model, known, external, flow, types, theme]);

  // edges of the chosen view; the other set stays hidden (the layout is shared, so nodes keep their place)
  useEffect(() => {
    const g = cy.current;
    if (!g) return;
    g.edges(".assoc, .extends").toggleClass("hidden", mode !== "associations");
    g.edges(".flow").toggleClass("hidden", mode !== "flow");
  }, [mode, theme, model]);

  useEffect(() => {
    const g = cy.current;
    if (!g) return;
    g.elements().removeClass("dim");
    g.$(":selected").unselect();
    if (!selected) return;
    const node = g.$id(selected);
    node.select();
    const near = node.closedNeighborhood().union(node.ancestors());
    g.elements().not(near).not(".category").addClass("dim");
  }, [selected, mode, theme]);

  const asset = types.find((a) => a.name === selected);
  return (
    <div className="grid gap-5 2xl:grid-cols-[minmax(0,1fr)_380px]">
      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div role="radiogroup" aria-label="Edges" className="inline-flex rounded-md border border-border bg-card p-0.5">
            {(
              [
                ["associations", "Associations"],
                ["flow", "Attack flow"],
              ] as const
            ).map(([m, label]) => (
              <button
                key={m}
                type="button"
                role="radio"
                aria-checked={mode === m}
                onClick={() => setMode(m)}
                className={cn("rounded px-3 py-1 text-[13px]", mode === m ? "bg-surface-hover text-foreground" : "text-muted-foreground hover:text-foreground")}
              >
                {label}
              </button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            {types.length} asset types · {model.associations.length} associations · {flow.length} attack-flow links
          </p>
        </div>
        <div ref={container} style={{ height: 520 }} className="rounded-lg border border-border bg-card" role="img" aria-label="Language graph" />
        <p className="text-xs text-muted-foreground">
          {mode === "associations"
            ? "Boxes are categories; dashed outline = abstract type, dashed line = extends, dotted = type from the base language."
            : "An arrow means: an attack step of the source type leads to a step of the target type (MAL “->”). Click a type to see which."}
        </p>
      </div>
      <aside className="space-y-3 rounded-lg border border-border bg-card p-4" aria-live="polite" aria-label="Asset type">
        {asset ? (
          <>
            <div>
              <h4 className="font-mono text-[15px] font-semibold">{asset.name}</h4>
              <p className="text-xs text-muted-foreground">
                {asset.is_abstract ? "abstract · " : ""}
                {lineage(model, asset.name).length > 1 ? `extends ${lineage(model, asset.name).slice(1).join(" → ")}` : "no parent type"}
              </p>
            </div>
            {asset.description && <p className="text-[13px] text-muted-foreground">{asset.description}</p>}
            <AssetSteps model={model} type={asset.name} onType={setSelected} />
          </>
        ) : (
          <p className="text-[13px] text-muted-foreground">Select an asset type to see its attack steps, defenses and where each step leads.</p>
        )}
      </aside>
    </div>
  );
}
