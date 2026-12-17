// "How to read this" boxes of the evaluation tabs (owner feedback, December 2026): every number shown in the
// Results and Judges tabs is explained where it is shown.
import type { ReactNode } from "react";

export function Explain({ title = "How to read this", children, open = false }: { title?: string; children: ReactNode; open?: boolean }) {
  return (
    <details className="rounded-lg border border-border bg-muted/30 p-3 text-sm" open={open}>
      <summary className="cursor-pointer font-medium">{title}</summary>
      <div className="mt-2 space-y-2 text-muted-foreground [&_strong]:text-foreground">{children}</div>
    </details>
  );
}

/** What each column of tables A, B, C, P and D means; only the columns of the shown table are listed. */
const COLUMNS: Record<string, string> = {
  "Syntax errors": "Error diagnostics of the independent stage-1 validator (compiler) on the final language. 0 = compiles. Deterministic, no judge.",
  "Semantic errors (strict)": "Requirements of the case catalogue (20 for case R) that the judges did not find, counting only exact names where the catalogue demands them. Lower is better.",
  "Semantic errors (lenient)": "As strict, but semantically equivalent names count as present. Lower is better.",
  "Time [s]": "Summed latency of all model calls of the unit (generation, repairs, rationale), measured by code. ER 2025 rows: published times.",
  Lines: "Lines of the generated .mal language.",
  Assets: "Assets defined in the generated language.",
  n: "Number of units (repetitions) behind the row. ER 2025 rows are single published measurements (n = 1).",
  "F1 ER 2025": "ExPerT F1 published in ER 2025 for this technique.",
  "F1 ER 2025 (counts)": "F1 recomputed from the counts published in ER 2025.",
  "Compiles 1st attempt": "Runs whose first generated language passed the independent validator, of all runs. Headline of table A: the historical MAL-LLM has a single call.",
  "Silent defects": "Defects in the historical MAL-LLM answers that no compiler sees: AND turned into OR, unknown step types, TTC parameters in the wrong order, variance used as standard deviation, dropped TTC parameters. Counted by code.",
  "a: ER 2025 output": "The stored ER 2025 output scored by this judge (experiment A-CAL, chosen as re-scored).",
  "b: historical prompt": "The historical MAL-LLM prompt with the generator of the row, scored by this judge.",
  "c: copilot": "The stage-1 copilot with the same generator, scored by this judge.",
  "b − a": "Model progress within one judge: historical prompt today minus the ER 2025 output.",
  "c − b": "Method gain within one judge: copilot minus historical prompt.",
  "n (b/c)": "Repetitions behind b and c.",
  "F1 ER 2025 published (calibration)": "ExPerT F1 published in ER 2025 (other judge procedure). Calibration of a only, not a comparison row.",
  Judge: "The judge of the row. Absolute values are comparable only within one judge; the row 'sign agreement' says on which sign the judges of the other families agree.",
  Metric: "F1, precision or recall of the ExPerT aspect matching, computed by code.",
  "Links P": "Precision of the instance model's links against the reference instance model.",
  "Links R": "Recall of the instance model's links against the reference instance model.",
  "Defense states P": "Precision of the enabled defenses against the reference.",
  "Defense states R": "Recall of the enabled defenses against the reference.",
  "Config J": "Mean Jaccard similarity of entry points, targets and variant defenses of the simulation config against the reference.",
  Probe: "A check whether a downstream copilot follows an upstream design decision (bound to a reference decision of stage 1 or to an instance element).",
  "artifact_only ≈ 100 %": "Yes when the probe also holds in at least 95 % of the artifact_only units: it does not discriminate between the context modes. Reported, not removed.",
  "(i) No leak in context and prompts": "Units in which the overridden decision appears neither in an assembled context nor in a prompt sent to a model. Must be all.",
  "(ii) Before: probe holds": "The probe of the overridden decision before the override.",
  "(ii) After: overridden convention": "After the override and regeneration: units that still follow the overridden convention.",
  "(ii) After: counter-convention": "After the override: units that follow the replacement (counter-convention).",
  "artifact_only level (B-ADH)": "How often the same probe holds with artifact_only in the companion B-ADH experiment.",
  "(ii) met": "Every unit follows the counter-convention, or the overridden convention holds at most at the artifact_only level.",
  "(iii) Replacement cited": "Units whose regenerated report cites the replacement decision.",
  "Reports without citations": "Regenerated reports that cite no decision at all.",
  Generator: "Model that generated the new language.",
  "F1 new": "ExPerT F1 of the new language against the reference language: aspects extracted and matched by the judges, precision, recall and F1 computed by code.",
  Content: "ExPerT rating of how well the content of the matched evidence agrees (judge rating, median level).",
  Style: "ExPerT rating of how well the modelling style of the matched evidence agrees (judge rating, median level).",
  "Probes held": "Share of the case's probes (checks whether a downstream copilot follows an upstream design decision) that held. Deterministic.",
  "Stages passed": "Share of units in which all three stages passed their validators and the report was produced.",
  "Type agreement": "Share of the reference instance model's components that were modelled with the same asset type.",
  "Input tokens": "Input tokens of all model calls of the unit (generators only, judges are counted separately).",
};

export function ResultsExplain({ columns }: { columns: string[] }) {
  const known = columns.filter((c) => COLUMNS[c]);
  return (
    <Explain>
      <p>
        <strong>One row</strong> is one method or condition; each new row combines several units (one run per case, condition and
        repetition). A cell such as <strong>1.5 [1.0–2.0] (1.0–3.0)</strong> reads:
      </p>
      <ul className="list-disc space-y-1 pl-5">
        <li><strong>1.5</strong> – the median over the repetitions of that row.</li>
        <li><strong>[1.0–2.0]</strong> – square brackets: lowest and highest value over the repetitions. Left out when all repetitions agree.</li>
        <li>
          <strong>(1.0–3.0)</strong> – round brackets, judged columns only: lowest and highest value of the single judges. A wide range means
          the result depends on which judge you ask.
        </li>
      </ul>
      <p>
        <strong>Judged columns</strong> use the judge-matrix headline: a judge never scores output of its own model family, so the main number
        is the mean of the other families. The round brackets include every judge, also the generator's own family, which is why their upper
        end can lie above the main number.
      </p>
      <p>
        <strong>ER 2025 rows</strong> are the published values of the paper, a single measurement each, kept as a reference; they are not
        recomputed. With <strong>Pilot results</strong> ticked the table shows the pilot units (one case, one repetition per condition) – a
        smoke test, not a result.
      </p>
      {known.length > 0 && (
        <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[12rem_1fr]">
          {known.map((c) => (
            <div key={c} className="contents">
              <dt className="font-medium text-foreground">{c}</dt>
              <dd>{COLUMNS[c]}</dd>
            </div>
          ))}
        </dl>
      )}
    </Explain>
  );
}

export function JudgesExplain() {
  return (
    <Explain>
      <p>
        Judged scorers (for example <strong>requirements</strong>) ask every judge the same question per unit: is requirement X present in the
        generated language? Each answer is one <strong>decision</strong>; for example 8 languages × 20 requirements = 160 decisions per decision type.
      </p>
      <ul className="list-disc space-y-1 pl-5">
        <li>
          <strong>Krippendorff's alpha</strong> – agreement of the judges beyond chance: 1 = always agree, 0 = as good as random, below 0 =
          systematic disagreement. Below <strong>0.4</strong> the cell has a warning: the result depends too much on the judge, and the spec
          asks to report it before trusting the numbers. 0.6–0.8 is substantial agreement.
        </li>
        <li>
          <strong>requirement_present</strong> is the lenient decision (equivalent names count), <strong>requirement_present_strict</strong>{" "}
          the strict one (exact names where the catalogue demands them).
        </li>
        <li>
          <strong>Uncertain</strong> – decisions without a majority. With two judges every disagreement is a tie; a third judge resolves them.
        </li>
        <li>
          <strong>Self vs. other family</strong> – mean value of the scorer (for requirements: semantic errors, lower = better) when a judge
          scores output of its own model family (self-judged) and output of other families. A clearly better self-judged value hints at
          self-preference (homologous bias). With only one other family, self-preference and a judge that is simply stricter or milder cannot
          be told apart; that needs a third judge.
        </li>
        <li>
          <strong>Uncertain decisions</strong> lists the tied or split decisions with every judge's answer side by side; the same key appearing
          again and again points to a requirement that the judges read differently.
        </li>
        <li>
          <strong>Judge calls</strong> – every judge call with its system prompt, prompt and raw answer (View), to check who was right.
        </li>
      </ul>
    </Explain>
  );
}

export function ProgressExplain() {
  return (
    <Explain title="What the unit states mean">
      <ul className="list-disc space-y-1 pl-5">
        <li><strong>Unit</strong> – one run: case | condition | repetition (pilot units start with <span className="font-mono">pilot|</span>).</li>
        <li><strong>pending</strong> – not started yet; <strong>running</strong> – the run is being generated or scored.</li>
        <li><strong>done</strong> – the independent validator passed; the gate was approved by eval-auto and the unit is scored.</li>
        <li>
          <strong>failed_validation</strong> – the output did not pass the validator, also after the repair rounds (the historical MAL-LLM
          process has none). A result, not a bug: it is scored like done (for example its syntax errors count).
        </li>
        <li><strong>error</strong> – the unit could not run (API key, quota, model not found …); the reason is listed. Resume runs it again.</li>
        <li><strong>not_run_budget</strong> / <strong>cancelled</strong> – stopped by the token budget or by you.</li>
      </ul>
    </Explain>
  );
}
