# Stage-3 simulation engine (ADR D-010, D-011)

Implementation: [`stages/stage3_sim/engine.py`](../../src/mal_copilot/stages/stage3_sim/engine.py).

## 1. Decision

The prototype uses its **own Monte Carlo engine on the mal-toolbox attack graph** instead of
mal-simulator. Reasons: (i) the semantics needed for the research questions (time to compromise,
earliest attack paths, defense variants) fit into a short, fully specified algorithm that can be
stated in the paper; (ii) exact reproducibility under a seed and common random numbers across
variants are easy to guarantee; (iii) mal-simulator's interface has changed considerably between
versions and targets step-wise agent simulations rather than repeated TTC sampling. mal-simulator
remains a possible alternative backend behind the same `run()` function.
**Status: PROPOSED – to be confirmed by the owner.**

## 2. Semantics

For iteration *i*, every attack step *v* receives a sampled time-to-compromise `ttc(v)`; defense
states are fixed (configuration > instance model > language default). With entry points *E*:

```
T(v) = 0                                         if v ∈ E (never blocked: an assumption)
T(v) = ∞                                         if mal-simulator considers v blocked
T(v) = min_{p ∈ parents(v)} T(p) + ttc(v)        if v is an OR step
T(v) = max_{p ∈ necessary parents(v)} T(p) + ttc(v)   if v is an AND step
```

**Which steps are blocked and which parents are necessary is taken from mal-simulator** (D-059):
the engine calls `malsim.mal_simulator.graph_utils.node_is_blocked` and
`malsim.mal_simulator.graph_processing.calculate_necessity` (mal-simulator 3.3.1, pinned) on the
mal-toolbox attack graph, once per set of enabled defenses (cached). In MAL terms: a condition
(enabled defense, `E` whose requirement resolves to no asset, `!E` whose requirement resolves to an
asset) blocks an AND child; it blocks an OR child only if *all* parents of that child are blocking
conditions. A disabled defense and a met `E`/`!E` requirement are not necessary for their AND
children. The engine only adds the Monte Carlo loop (sampling, min/max propagation), which
mal-simulator does not offer as repeated earliest-compromise sampling.

`T` is computed with a Dijkstra-style label-setting algorithm (non-negative weights, each node
settled once). A target counts as compromised if `T(target) ≤ H` (time horizon). The *critical
path* follows, from the target backwards, the parent that determined `T` (for AND steps the
necessary parent with the largest time).

With TTCs ignored, the engine reaches exactly the steps of the qualitative reachability analysis
(`docs/notes/analysis.md`); `tests/unit/test_semantics_agreement.py` checks this on the demo, L1–L3 and
a toy language with a guarded AND step, an existence condition and a defense on an OR step.

## 3. Distributions

| MAL | Sampling |
|---|---|
| `Exponential(λ)` | `expovariate(λ)` (mean 1/λ) |
| `Gamma(k, θ)`, `LogNormal(μ, σ)`, `Uniform(a, b)`, `Pareto(m, α)` | standard library samplers |
| `TruncatedNormal(μ, σ)` | normal, resampled until ≥ 0 |
| `Binomial(n, p)` | number of successes |
| `Bernoulli(p)` | 0 with probability p, else ∞ (step feasible or not) |
| `Bernoulli(p) * X` | X with probability p, else ∞ |
| `EasyAndCertain` / `HardAndCertain` / `VeryHardAndCertain` | `Exponential(1)` / `(0.1)` / `(0.01)` |
| `…AndUncertain` | `Bernoulli(0.5) * …AndCertain` |
| `Zero`, `Enabled` / `Infinity`, `Disabled` | 0 / ∞ |
| arithmetic `+ - * / ^` | applied to samples |

Validated against analytic results in the tests: a chain `Exp(1) → Exp(0.5)` has mean 3 and
`P(T ≤ 3) = 1 − 2e^{−1.5} + e^{−3}`.

## 4. Reproducibility and common random numbers

Iteration *i* uses `random.Random(seed · 1 000 003 + i)` and draws the TTC samples of all steps
and the defense draws in a fixed, sorted order **before** applying the variant. Therefore all
variants see identical random numbers, and differences between variants are caused only by the
changed defense states (paired comparison). Tested in `test_common_random_numbers_across_variants`.

## 5. Change in engine 1.1 (D-059)

Engine 1.0 blocked every child of an enabled defense (also OR steps and guarded entry points) and
treated `E`/`!E` steps like attack steps (an AND step with an existence parent was never reached).
Engine 1.1 uses the mal-simulator rules above. For the demo and the reference cases L1–L3 (and the
study case E5, which uses the L3 language) the metrics are byte-identical apart from the engine
version: none of them has a defense on an OR step or an existence step.

## 6. Not modelled

Model effects (`+>`, `->` overrides at runtime) and detectors are not simulated. Existence steps are
conditions evaluated once from the instance model (mal-toolbox `existence_status`), as in mal-simulator.
