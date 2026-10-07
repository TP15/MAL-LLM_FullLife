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
T(v) = 0                                         if v ∈ E
T(v) = ∞                                         if an enabled defense is a parent of v
T(v) = min_{p ∈ parents(v)} T(p) + ttc(v)        if v is an OR step
T(v) = max_{p ∈ parents(v)} T(p) + ttc(v)        if v is an AND step (attack-step parents)
```

`T` is computed with a Dijkstra-style label-setting algorithm (non-negative weights, each node
settled once). A target counts as compromised if `T(target) ≤ H` (time horizon). The *critical
path* follows, from the target backwards, the parent that determined `T` (for AND steps the parent
with the largest time).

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

## 5. Open point: defenses that reach OR steps

mal-simulator blocks an AND step if *any* parent defense is enabled, but an OR step only if *all*
its parents block it; a disabled defense is not a precondition of an AND step. The engine above
blocks every child of an enabled defense, i.e. it treats OR children like AND children. For
languages that follow the MAL pattern (guarded steps are AND steps - enforced by the prompt and
reported by the `MAL_DEFENSE_GUARDS_OR_STEP` lint) both semantics give identical results; this was
verified on the demo case (identical metrics before and after converting its guarded steps to AND
steps). Aligning the OR case with mal-simulator is a one-line change in `_propagate`; it is left
open until the simulation method is confirmed by the owner (D-010).

## 6. Not modelled

`E`/`!E` existence steps, model effects (`+>`, `->` overrides at runtime) and detectors are not
simulated; existence steps are treated like ordinary steps of the graph. The demo languages do not
use them.
