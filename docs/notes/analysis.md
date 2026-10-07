# Qualitative attack-graph analysis with mal-toolbox

*WP4b, ADRs D-026 (advisory, not a gate), D-027 (semantics), D-028 (validation of external models).
Code: [`src/mal_copilot/analysis/`](../../src/mal_copilot/analysis/), validator
[`validators/toolbox_model.py`](../../src/mal_copilot/validators/toolbox_model.py).*

## 1. Purpose

The Monte Carlo engine of stage 3 estimates *how likely* and *how fast* an attacker reaches a target.
The analyses described here answer the preceding, qualitative questions exactly and
deterministically:

* Can the attacker reach the target **at all**, and through which steps?
* Which **single defense** is sufficient to cut the attacker off? Which **minimal combinations**?
* What changes if an association is removed, e.g. a server is moved out of a network (**what-if**)?
* Which **graph paths** lead from one step to another, and which steps on them cannot actually be
  reached under MAL semantics?

They work on any instance model in mal-toolbox format: the stage-2 artifact of a run
(`GET /v1/runs/{id}/instance/analysis`, `mal-copilot toolbox run`) or an external model file
(`POST /v1/toolbox/analyze`, `mal-copilot toolbox analyze`). The model is validated first
(§5); only a valid model is analysed.

## 2. Semantics (D-027)

Let *G* be the mal-toolbox attack graph: one node per asset × step, edges from a step to the steps
it leads to. Attack steps are `or` and `and` nodes. *Conditions* are defense (`#`) and existence
(`E`, `!E`) nodes; in mal-toolbox they are parents of the steps they guard. A condition **holds** if

* a defense is not enabled. mal-toolbox encodes a defense as `Bernoulli(p)`, `p` = probability of
  being enabled. A defense counts as enabled only with `p = 1`; defenses with `0 < p < 1` are
  treated as disabled (worst case for the defender) and listed as *uncertain*;
* an `E` step's requirement resolves to at least one asset (`existence_status = True`);
* a `!E` step's requirement resolves to no asset (`existence_status = False`).

Given entry points *E*, the set *R* of reached steps is the least set such that

1. *E* ⊆ *R* – entry points are an assumption about what the attacker already holds and are
   reached unconditionally, even if a condition guards them;
2. an OR step is in *R* if at least one of its attack-step parents is in *R*;
3. an AND step is in *R* if all of its attack-step parents (at least one) are in *R* and all its
   condition parents hold. An AND step without attack-step parents is therefore reachable only as an
   entry point.

Conditions never block OR steps: an enabled defense only blocks AND steps (MAL semantics; the
stage-1 lint `MAL_DEFENSE_GUARDS_OR_STEP` warns about defenses on OR steps). Time-to-compromise
distributions are ignored.

**Differences to the Monte Carlo engine.** The engine of WP5 (left unchanged until the owner provides
the simulation context) treats three cases differently:

| Case | This analysis | Engine (WP5) |
|---|---|---|
| OR step with an enabled defense parent | reachable via its other parents | blocked ([simulation_engine.md](simulation_engine.md), open point) |
| entry point guarded by an enabled defense | reached (assumption) | skipped |
| AND step with an `E`/`!E` parent | condition evaluated from `existence_status` | the existence step counts as an attack parent that is never reached, so the AND step is never reached |

Results of the two can therefore be compared only for models in which none of these cases occurs. The
demo case with its configured entry points (`alice:receivePhishing`, `office-lan:access`) is such a
model; an entry point like `alice:clickLink` with `alice:securityAwarenessTraining` enabled is not.

## 3. Algorithms

| Analysis | Method | Cost |
|---|---|---|
| Reachability, attack depth, witness | label-setting (Dijkstra-like) with unit weights: `depth(OR) = min + 1`, `depth(AND) = max + 1` over parent depths; AND steps are released when their last attack parent is settled | O(*E* log *V*) |
| Plain reachability | descendants along child edges (equals `networkx.descendants` on `attack_graph_to_nx`) | O(*V* + *E*) |
| Single-defense impact | reachability with each non-enabled defense enabled | *D* × reachability |
| Minimal blocking sets | candidates = non-enabled defenses guarding a reached AND step; combinations by increasing size up to `MALC_ANALYSIS_MAX_CUT_SIZE`, supersets of found sets skipped | ≤ Σ<sub>k</sub> C(*D*, *k*) × reachability |
| Variants | reachability with the variant's defense states on top of the baseline | per variant |
| What-if association cuts | copy the model, remove the associations, `partially_regenerate_graph`, reachability | one partial regeneration |
| Paths | mal-toolbox pattern finder `[source, ANY × 0..h-1, target]`, shortest first, bounded by `MALC_ANALYSIS_MAX_PATH_HOPS` / `MALC_ANALYSIS_MAX_PATHS` | exponential in *h* |

The *witness* of a reached target follows the parents that determined each depth (one for OR, all
attack parents for AND). It is a set of steps that together realise the target – an attack tree,
not a single path.

Properties checked by tests ([`tests/unit/test_analysis.py`](../../tests/unit/test_analysis.py),
partly with Hypothesis on random graphs):

* reached steps ⊆ plain reachability (the plain graph is an over-approximation);
* enabling more defenses never reaches more steps (monotonicity), which justifies reporting only
  minimal blocking sets;
* every depth satisfies the OR-min / AND-max rule;
* the incremental update after an association cut equals a full regeneration.

## 4. Results on the demo case

`cases/demo/expected/toolbox_analysis.md` (regression oracle, entry points and target from the
stage-3 configuration):

* 18 of 19 attack steps are reachable; plain reachability reports 19. The difference,
  `laptop-alice:exploitVulnerability`, is an AND step blocked by the enabled defense
  `laptop-alice:patched`.
* `customer-db:exfiltrate` is reachable with attack depth 5 via the unpatched database server.
* The only single defense that cuts off the target is `customer-db:encrypted`. Minimal pairs:
  `db-server:patched` together with any of `alice:securityAwarenessTraining`, `cred-alice:mfa`,
  `cred-admin:mfa`.
* Both variants of the configuration leave the target reachable, which matches the simulation
  (success probabilities 0.725 and 0.988 instead of 0.9955): the variants change *how likely* the
  compromise is, not *whether* it is possible.

## 5. Validation of external models (D-028)

mal-toolbox 2.11.0 silently accepts several faults and aborts at the first of the others
([maltoolbox_api.md](maltoolbox_api.md) §1). `ToolboxModelChecker` therefore checks the raw model
file first and reports every fault with a stable code (`TBX_*`, listed in the module docstring);
only a model without errors is loaded into mal-toolbox and analysed.

## 6. Limitations

* Qualitative only: no time, no probabilities (use the simulation for those).
* Uncertain defenses are treated as disabled; a different policy changes the results.
* Blocking sets are complete only up to the configured size; "none found" means "none up to *k*".
* Path enumeration is exponential in the hop limit and ignores AND semantics (steps that are not
  reachable are marked, but a path is not an attack on its own).
* Model effects (`A>`/`R>`) and detectors are not interpreted; mal-toolbox represents them but
  does not apply them.
