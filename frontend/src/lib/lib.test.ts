import { describe, expect, it } from "vitest";
import { USE_CASE_INPUT, useCaseRunName } from "./useCase";
import { attributeArtifact } from "./attribution";
import { cdf } from "./cdf";
import { decisionsFor, matches, splitInstanceStep } from "./elements";
import { asTab, defaultTab, evalLink, legacyEvalRedirect, unitProgress } from "./evalContext";
import { buildOverrides, factorApplies, fromTemplate, offline, plan, problems } from "./experimentForm";
import { clearKeys, llmHeaders, llmReady, loadSettings, saveSettings } from "./settings";
import type { DesignDecision, EvalExperiment, EvalTemplate, StageArtifact, TokenLedgerEntry, TraceResult } from "./types";
import { attackFlow, reachTarget, stepsOf, ttcText, type MalModel } from "./language";
import { ALL_ATTACKERS, attackerState } from "./attackers";
import { docGroups, resolveDocLink } from "./docs";

const entry = (purpose: string, time: string, model = "m"): TokenLedgerEntry => ({
  stage: "dsl", purpose, provider: "p", model, input_tokens: 1, output_tokens: 1, cached_tokens: 0,
  latency_ms: 1, attempt: 1, succeeded: true, timestamp: time,
});
const artifact = (time: string, by: "copilot" | "human" = "copilot", kind = "mal_source"): StageArtifact => ({
  artifact_id: "a", run_id: "r", stage: "dsl", kind, version: 1, blob_uri: "", sha256: "", size_bytes: 0,
  media_type: "", created_by: by, supersedes: null, validation: null, created_at: time,
});

describe("artifact attribution", () => {
  const ledger = [entry("generation", "2026-01-01T00:00:01Z", "gen-1"), entry("rationale", "2026-01-01T00:00:02Z", "cheap"),
    entry("retry", "2026-01-01T00:00:05Z", "gen-2")];
  it("uses the latest producing call before the version", () => {
    expect(attributeArtifact({ token_ledger: ledger }, artifact("2026-01-01T00:00:03Z")).label).toBe("p · gen-1");
    expect(attributeArtifact({ token_ledger: ledger }, artifact("2026-01-01T00:00:06Z")).purpose).toBe("retry");
  });
  it("names human edits and engine output", () => {
    expect(attributeArtifact({ token_ledger: ledger }, artifact("2026-01-01T00:00:06Z", "human")).label).toBe("human edit");
    expect(attributeArtifact({ token_ledger: ledger }, artifact("2026-01-01T00:00:06Z", "copilot", "metrics")).label).toContain("engine");
  });
});

describe("element names", () => {
  it("matches at dot boundaries only", () => {
    expect(matches("Host", "Host.compromise")).toBe(true);
    expect(matches("Host", "HostX.compromise")).toBe(false);
    expect(matches("inst:web01", "inst:web01.read")).toBe(true);
  });
  it("finds the decisions that affect an element", () => {
    const d = { decision_id: "D-001", affected_elements: ["Machine"] } as DesignDecision;
    expect(decisionsFor("Machine.login", [d])).toHaveLength(1);
    expect(splitInstanceStep("inst:customer-db.exfiltrate")).toEqual({ asset: "customer-db", step: "exfiltrate" });
  });
});

describe("CDF", () => {
  it("ends at the success probability", () => {
    const raw = { engine: "", seed: 1, iterations: 4, variants: { base: [{ t: 1 }, { t: 2 }, { t: null }, { t: 50 }] } };
    const points = cdf(raw, "t", 10, 10);
    expect(points[0].base).toBe(0);
    expect(points[points.length - 1].base).toBe(0.5);
  });
});

class MemoryStore {
  data = new Map<string, string>();
  getItem(k: string) { return this.data.get(k) ?? null; }
  setItem(k: string, v: string) { this.data.set(k, v); }
  removeItem(k: string) { this.data.delete(k); }
}

describe("settings and keys", () => {
  it("migrates the original frontend's Gemini key", () => {
    const local = new MemoryStore();
    local.setItem("mal-llm-api-key", "AIza-old");
    expect(loadSettings(local, new MemoryStore()).providers.gemini.apiKey).toBe("AIza-old");
  });
  it("keeps keys in session storage when not remembered", () => {
    const local = new MemoryStore();
    const session = new MemoryStore();
    const settings = { activeProvider: "openai", rememberKeys: false, supervisor: "ann",
      providers: { openai: { apiKey: "sk-1", mainModel: "gpt-5.5", lightModel: "gpt-5-mini" } } };
    saveSettings(settings, local, session);
    expect([...local.data.values()].join()).not.toContain("sk-1");
    expect(loadSettings(local, session).providers.openai.apiKey).toBe("sk-1");
    expect(llmHeaders(settings)).toEqual({ "X-LLM-Provider": "openai", "X-LLM-Model": "gpt-5.5", "X-LLM-Light-Model": "gpt-5-mini", "X-LLM-Api-Key": "sk-1" });
    clearKeys(local, session);
    expect(loadSettings(local, session).providers.openai.apiKey).toBe("");
  });
  it("needs a key unless the server has credentials", () => {
    const s = { activeProvider: "gemini", rememberKeys: true, supervisor: "", providers: {} };
    expect(llmReady(s, () => false)).toBe(false);
    expect(llmReady(s, () => true)).toBe(true);
  });
});

describe("experiment form", () => {
  const tpl: EvalTemplate = {
    id: "Q1", title: "t", question: "q", generation: "stage1", cases: ["L1", "L2"], repetitions: 5,
    scorers: ["s"], judges: ["gemini", "anthropic", "openai"],
    factors: { provider: ["gemini", "anthropic", "openai"], pipeline: ["copilot", "baseline"] },
  };

  it("sends nothing when the form equals the template", () => {
    expect(buildOverrides(tpl, fromTemplate(tpl))).toEqual({});
  });

  it("sends only the changed fields", () => {
    const form = fromTemplate(tpl);
    form.repetitions = 2;
    form.factors.provider = ["gemini"];
    expect(buildOverrides(tpl, form)).toEqual({ repetitions: 2, factors: { provider: ["gemini"] } });
  });

  it("offline variant uses fake generator and fake judges", () => {
    const form = offline(fromTemplate(tpl), tpl);
    expect(buildOverrides(tpl, form)).toEqual({
      repetitions: 1, judges: ["fake-a", "fake-b", "fake-c"], factors: { provider: ["fake"] },
    });
  });

  it("counts conditions and units", () => {
    expect(plan(tpl, fromTemplate(tpl))).toEqual({ conditions: 6, units: 60 });
    expect(plan({ ...tpl, generation: "none" }, fromTemplate(tpl)).units).toBe(0);
  });

  it("reports empty selections", () => {
    const form = fromTemplate(tpl);
    form.cases = [];
    form.judges = [];
    form.factors.pipeline = [];
    expect(problems(tpl, form)).toHaveLength(3);
    expect(problems(tpl, fromTemplate(tpl))).toEqual([]);
  });

  it("offers factors only where they apply", () => {
    expect(factorApplies("retrieval", "stage1")).toBe(true);
    expect(factorApplies("context_mode", "stage1")).toBe(false);
    expect(factorApplies("context_mode", "lifecycle")).toBe(true);
    expect(factorApplies("provider", "none")).toBe(false);
  });
});

describe("evaluation context", () => {
  it("opens a finished experiment on its results, every other one on the run tab", () => {
    expect(defaultTab("finished")).toBe("results");
    expect(defaultTab("running")).toBe("run");
    expect(defaultTab(undefined)).toBe("run");
  });

  it("maps the tabs of the former single page", () => {
    expect(asTab("progress")).toBe("run");
    expect(asTab("export")).toBe("run");
    expect(asTab("judges")).toBe("judges");
    expect(asTab("cases")).toBeNull();
    expect(asTab(null)).toBeNull();
  });

  it("links to a tab and unit of an experiment", () => {
    expect(evalLink("Q1 a", "run", "pilot|R|x|1")).toBe("/eval/Q1%20a?tab=run&unit=pilot%7CR%7Cx%7C1");
    expect(evalLink("Q1")).toBe("/eval/Q1?tab=run");
  });

  it("redirects old links to the experiment page", () => {
    expect(legacyEvalRedirect(new URLSearchParams("exp=Q1&tab=progress&unit=u1"))).toBe("/eval/Q1?tab=run&unit=u1");
    expect(legacyEvalRedirect(new URLSearchParams("tab=experiments"))).toBeNull();
  });

  it("counts the units of the last start", () => {
    const base = { units: { done: 3, running: 1, failed_validation: 1 }, pilot_units: { done: 2 } } as unknown as EvalExperiment;
    expect(unitProgress({ ...base, last_start_pilot: false })).toEqual({ done: 4, total: 5 });
    expect(unitProgress({ ...base, last_start_pilot: true })).toEqual({ done: 2, total: 2 });
    const unit = (unit_id: string, status: string, pilot = false) => ({ unit_id, status, pilot }) as NonNullable<EvalExperiment["unit_list"]>[number];
    expect(unitProgress({ ...base, last_start_pilot: false, unit_list: [unit("a", "done"), unit("fixed:x", "done"), unit("b", "running"), unit("c", "done", true)] })).toEqual({ done: 1, total: 2 });
  });
});

describe("use case of a run", () => {
  it("names the run after the case and the time", () => {
    expect(useCaseRunName("L3", new Date(2026, 11, 12, 9, 5))).toBe("L3 09:05");
  });
  it("maps each stage to the case file that is its input", () => {
    expect(USE_CASE_INPUT.instance?.file).toBe("system");
    expect(USE_CASE_INPUT.simulation?.file).toBe("analysis");
  });
});

describe("api request", () => {
  it("returns nothing for 204 even with a JSON content type (DELETE, D-063)", async () => {
    const { request } = await import("./api");
    const original = globalThis.fetch;
    globalThis.fetch = (async () => new Response(null, { status: 204, headers: { "content-type": "application/json" } })) as typeof fetch;
    try {
      await expect(request<void>("/v1/runs/x", { method: "DELETE" })).resolves.toBeUndefined();
    } finally {
      globalThis.fetch = original;
    }
  });
});

// ---- D-064: language graph helpers and the attacker view of stage 3 ---------------------------------


const lang: MalModel = {
  language_id: "t",
  version: "1",
  categories: [
    {
      name: "System",
      assets: [
        { name: "Machine", is_abstract: true, extends: null, attack_steps: [{ name: "connect", step_type: "or", reaches: ["access"] }, { name: "access", step_type: "and", reaches: ["data.read"] }] },
        { name: "Server", is_abstract: false, extends: "Machine", attack_steps: [{ name: "access", step_type: "and", append_reaches: true, reaches: ["data.delete"] }, { name: "patched", step_type: "defense" }] },
        { name: "Data", is_abstract: false, extends: null, attack_steps: [{ name: "read", step_type: "or", ttc: { distribution: "Exponential", parameters: [0.5] } }, { name: "delete", step_type: "or" }] },
      ],
    },
  ],
  associations: [{ name: "Storage", left_asset: "Machine", left_field: "hosts", right_asset: "Data", right_field: "data" }],
};

describe("language helpers", () => {
  it("resolves inherited steps and appends reaches for +>", () => {
    const steps = stepsOf(lang, "Server");
    expect(steps.map((s) => s.name)).toEqual(["connect", "access", "patched"]);
    expect(steps[0]).toMatchObject({ declaredBy: "Machine", inherited: true });
    expect(steps[1]).toMatchObject({ declaredBy: "Server", inherited: false, reaches: ["data.read", "data.delete"] });
  });
  it("follows association fields from inherited types", () => {
    expect(reachTarget(lang, "Server", "data.read")).toEqual({ type: "Data", step: "read" });
    expect(reachTarget(lang, "Server", "access")).toEqual({ type: "Server", step: "access" });
    expect(reachTarget(lang, "Server", "(data \\/ x).read").type).toBeNull();
  });
  it("collects attack flow between types and formats TTC", () => {
    const flows = attackFlow(lang);
    expect(flows.map((f) => `${f.source}->${f.target}`).sort()).toEqual(["Machine->Data", "Server->Data"]);
    expect(flows.find((f) => f.source === "Server")!.steps).toEqual(["access → read", "access → delete"]);
    expect(ttcText({ distribution: "Exponential", parameters: [0.5] })).toBe("Exponential(0.5)");
    expect(ttcText(null)).toBe("");
  });
});

describe("attacker view", () => {
  const trace: TraceResult = {
    engine: "e", variant: "baseline", iteration: 0, iterations: 10, horizon: 10,
    targets: ["inst:db.read"],
    attackers: [
      { name: "a", entry_points: ["inst:pc.connect"], steps: [{ step: "inst:pc.connect", time: 0, via: null }, { step: "inst:srv.access", time: 2, via: "inst:pc.connect" }, { step: "inst:db.read", time: 5, via: "inst:srv.access" }] },
      { name: "b", entry_points: ["inst:srv.connect"], steps: [{ step: "inst:srv.connect", time: 0, via: null }] },
    ],
    combined: {
      entry_points: ["inst:pc.connect", "inst:srv.connect"],
      steps: [{ step: "inst:pc.connect", time: 0, via: null }, { step: "inst:srv.connect", time: 0, via: null }, { step: "inst:srv.access", time: 1, via: "inst:srv.connect" }, { step: "inst:db.read", time: 3, via: "inst:srv.access" }],
    },
  };
  it("places each attacker at its latest step and marks the target", () => {
    const v = attackerState(trace, "a", 2.5);
    expect(v.states.srv).toMatchObject({ state: "current", note: "a" });
    expect(v.states.pc).toMatchObject({ state: "reached", entry: true });
    expect(v.states.db).toMatchObject({ state: "target", target: true });
    expect(v.moves).toEqual([["pc", "srv"]]);
    expect(v.targetsReached).toEqual([]);
  });
  it("shows the combined run with every attacker's own position", () => {
    const v = attackerState(trace, ALL_ATTACKERS, 3);
    expect(v.targetsReached.map((s) => s.step)).toEqual(["inst:db.read"]);
    expect(v.states.db.state).toBe("target-reached");
    expect(v.states.srv).toMatchObject({ state: "current", note: "a, b" });
    expect(v.reachedSteps).toBe(4);
    expect([...v.stepsOn("srv")].sort()).toEqual(["access", "connect"]);
  });
});

describe("documentation page", () => {
  const entries = [
    { path: "README.md", title: "MAL Copilot", group: "README" as const },
    { path: "frontend/README.md", title: "Web UI", group: "README" as const },
    { path: "docs/protocol.md", title: "Protocol", group: "Documentation" as const },
    { path: "docs/plan/DECISIONS.md", title: "Decision log", group: "Documentation" as const },
  ];
  it("groups READMEs by folder and docs by subfolder", () => {
    const groups = docGroups(entries);
    expect(groups.map((g) => g.label)).toEqual(["READMEs", "Documentation", "Plan and specs"]);
    expect(groups[0].items.map((i) => i.label)).toEqual(["Repository", "frontend"]);
    expect(docGroups(entries, "decision").flatMap((g) => g.items.map((i) => i.path))).toEqual(["docs/plan/DECISIONS.md"]);
  });
  it("resolves relative links between listed documents only", () => {
    const known = new Set(entries.map((e) => e.path));
    expect(resolveDocLink("README.md", "docs/plan/DECISIONS.md#d-064", known)).toBe("/docs?path=docs%2Fplan%2FDECISIONS.md");
    expect(resolveDocLink("docs/plan/DECISIONS.md", "../protocol.md", known)).toBe("/docs?path=docs%2Fprotocol.md");
    expect(resolveDocLink("docs/protocol.md", "/frontend/README.md", known)).toBe("/docs?path=frontend%2FREADME.md");
    expect(resolveDocLink("README.md", "src/mal_copilot/config.py", known)).toBeNull();
    expect(resolveDocLink("README.md", "#usage", known)).toBeNull();
  });
});
