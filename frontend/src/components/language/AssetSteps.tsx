import { reachTarget, stepsOf, ttcText, type MalModel, type ResolvedStep } from "@/lib/language";
import { cn } from "@/lib/utils";

const KIND: Record<ResolvedStep["step_type"], { sign: string; word: string }> = {
  or: { sign: "|", word: "any parent" },
  and: { sign: "&", word: "all parents" },
  defense: { sign: "#", word: "defense" },
};

/**
 * The attack steps and defenses an asset type offers, own and inherited (D-064). Shown for a type in
 * stage 1 and for an instance asset in stage 2, where ``defenses`` gives the instance's on/off state.
 */
export function AssetSteps({
  model,
  type,
  defenses,
  onType,
  highlight,
}: {
  model: MalModel | null;
  type: string;
  defenses?: { name: string; enabled: boolean }[];
  onType?: (type: string) => void;
  /** step names to mark, e.g. the steps an attacker reached */
  highlight?: Set<string>;
}) {
  const steps = stepsOf(model, type);
  if (!model) return <p className="text-[13px] text-muted-foreground">The approved language is not available.</p>;
  if (!steps.length) return <p className="text-[13px] text-muted-foreground">{type} has no attack steps.</p>;
  const attack = steps.filter((s) => s.step_type !== "defense");
  const guards = steps.filter((s) => s.step_type === "defense");
  const state = new Map((defenses ?? []).map((d) => [d.name, d.enabled]));
  return (
    <div className="space-y-4">
      <StepTable title={`Attack steps · ${attack.length}`} steps={attack} model={model} type={type} onType={onType} highlight={highlight} />
      {guards.length > 0 && (
        <StepTable title={`Defenses · ${guards.length}`} steps={guards} model={model} type={type} onType={onType} state={defenses ? state : undefined} />
      )}
    </div>
  );
}

function StepTable({
  title,
  steps,
  model,
  type,
  onType,
  state,
  highlight,
}: {
  title: string;
  steps: ResolvedStep[];
  model: MalModel;
  type: string;
  onType?: (type: string) => void;
  state?: Map<string, boolean>;
  highlight?: Set<string>;
}) {
  return (
    <section aria-label={title} className="space-y-1.5">
      <h5 className="label-quiet">{title}</h5>
      <ul className="divide-y divide-border rounded-md border border-border">
        {steps.map((st) => (
          <li key={st.name} className={cn("space-y-0.5 px-3 py-2 text-[13px]", highlight?.has(st.name) && "bg-error/[0.08]")}>
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="w-3 shrink-0 font-mono text-xs text-muted-foreground" title={KIND[st.step_type].word}>
                {KIND[st.step_type].sign}
              </span>
              <span className="font-mono text-[12.5px] font-medium">{st.name}</span>
              {st.inherited && <span className="text-xs text-muted-foreground">from {st.declaredBy}</span>}
              {state && (
                <span className={cn("rounded px-1.5 text-xs font-medium leading-5", state.get(st.name) ? "bg-ok/10 text-ok" : "bg-muted text-muted-foreground")}>
                  {state.has(st.name) ? (state.get(st.name) ? "on" : "off") : "default"}
                </span>
              )}
              {highlight?.has(st.name) && <span className="rounded bg-error/10 px-1.5 text-xs font-medium leading-5 text-error">reached</span>}
              {st.ttc && <span className="ml-auto font-mono text-xs text-muted-foreground">{ttcText(st.ttc)}</span>}
            </div>
            {st.description && <p className="pl-5 text-xs text-muted-foreground">{st.description}</p>}
            {(st.reaches ?? []).length > 0 && (
              <p className="flex flex-wrap gap-x-2 pl-5 text-xs">
                <span className="text-muted-foreground">leads to</span>
                {(st.reaches ?? []).map((r) => {
                  const t = reachTarget(model, type, r);
                  return t.type && t.type !== type && onType ? (
                    <button key={r} type="button" className="link font-mono" onClick={() => onType(t.type!)} title={`${t.type}.${t.step}`}>
                      {r}
                    </button>
                  ) : (
                    <span key={r} className="font-mono">
                      {r}
                    </span>
                  );
                })}
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
