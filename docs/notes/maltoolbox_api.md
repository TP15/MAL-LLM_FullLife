# mal-toolbox 2.11.0: behaviour relevant for validation and analysis

*Findings from probing the installed library (WP4b M1). Complements
[maltoolbox_format.md](maltoolbox_format.md) (file format, WP4 M1) and the owner's usage guide for
mal-toolbox 2.11.0. Every statement below was checked against the installed version with the demo
language `cases/demo/expected/language.mal` and model `cases/demo/expected/instance_model.json`.*

## 1. Loading a model: what mal-toolbox checks and what it does not

`Model.load_from_file(path, lang_graph)` dispatches on the file suffix and calls the private
`Model._from_dict(data, lang_graph)`. That method adds the assets with `Model.add_asset` and the
associations with `ModelAsset.add_associated_assets`. The table lists how it treats faulty input.

| Fault in the model file | mal-toolbox 2.11.0 | `ToolboxModelChecker` |
|---|---|---|
| unknown asset type | `ValueError` listing valid types (aborts) | `TBX_UNKNOWN_TYPE` |
| abstract asset type | **accepted silently** | `TBX_ABSTRACT_TYPE` |
| two assets with the same name | **renamed silently** to `"<name>:<id>"` – attack-graph full names change | `TBX_DUPLICATE_NAME` |
| defense the type does not have | **accepted silently**; it never appears in the attack graph | `TBX_UNKNOWN_DEFENSE` |
| defense value outside [0, 1] | accepted (it becomes a `Bernoulli` argument) | `TBX_DEFENSE_VALUE` |
| unknown association field | `ValueError` from `add_associated_assets` (aborts); `validate_associated_assets` called directly raises `LookupError` | `TBX_UNKNOWN_FIELD` |
| association to a non-existing asset id | bare `KeyError: 99` (aborts) | `TBX_UNKNOWN_ASSET` |
| linked asset of the wrong type | `TypeError` (aborts) | `TBX_INCOMPATIBLE_ENDPOINT` |
| upper multiplicity exceeded | `ValueError` (aborts) | `TBX_MULTIPLICITY_MAX` |
| lower multiplicity not met | **not checked** | `TBX_MULTIPLICITY_MIN` |
| asset without `associated_assets` | bare `KeyError: 'associated_assets'` | `TBX_FORMAT` |
| asset given as bare type string | allowed by `add_asset`, then `KeyError` when links are read | `TBX_FORMAT` |
| no `metadata` | bare `KeyError: 'metadata'` | `TBX_FORMAT` |
| `metadata.langID`/`langVersion` of another language | **not compared** | `TBX_LANGUAGE_MISMATCH` (warning) |

Consequence: a model that mal-toolbox loads is not necessarily a correct instance of the language,
and a model it refuses is reported only up to the first fault. The checker therefore validates the
raw file completely and calls mal-toolbox only when no error was found (D-028). It reads JSON and
YAML with one YAML parser (JSON is a subset of YAML).

## 2. Attack graph

* `AttackGraph(lang_graph, model)` builds the graph without writing files (unlike
  `create_attack_graph`, which writes into `logs/`).
* One node per asset × step, `full_name = "<asset name>:<step name>"`; `node.type` is one of
  `or`, `and`, `defense`, `exist`, `notExist`; `children`/`parents` are sets of nodes.
* **Defenses are parents of the steps they guard.** A defense set in the model gets
  `ttc = {"type": "function", "name": "Bernoulli", "arguments": [p]}` with `p` the probability that
  the defense is enabled; otherwise the language default is used (`Enabled`, `Disabled`,
  `Bernoulli(p)`).
* Existence steps (`E`, `!E`) carry `existence_status` (bool); all other nodes `None`.
* Tags such as `@entrypoint` are in `node.tags`. The demo language has none, so the demo takes its
  entry points from the stage-3 configuration.

Demo instance: 25 nodes (19 attack steps, 6 defenses); `attack_graph_to_nx` gives a `DiGraph`
with 25 nodes and 28 edges.

## 3. Incremental updates

`partially_regenerate_graph(new_assets=, new_associations=, removed_assets=, removed_associations=)`
updates an existing graph after the model was changed; associations are `(asset, field, other)`
tuples seen from the first asset. Removing `db-server.networks -> office-lan` from the demo and
updating the graph incrementally gives exactly the graph of a full regeneration (same full names,
same children); the test suite keeps this as a regression check
(`tests/unit/test_analysis.py`). The model must be changed first, the graph second.

## 4. Pattern finder and networkx

* `SearchPattern([SearchCondition(...), ...]).find_matches(graph)` enumerates node sequences along
  child edges; `SearchCondition(matches, greedy=False, min_repeated=1, max_repeated=1)`,
  `SearchCondition.ANY` matches every node. Cycles are not revisited.
* `attack_graph_to_nx(graph)` returns a `networkx.DiGraph` keyed by node id with `full_name` as
  attribute. Plain graph reachability ignores AND semantics and defenses; it is an
  over-approximation of what an attacker can reach ([analysis.md](analysis.md) quantifies it).

## 5. Side effects

Importing `maltoolbox` creates `logs/` in the working directory; `maltoolbox_env.maltoolbox_modules()`
redirects it to the temp directory. `maltoolbox.visualization` imports without a running Neo4j or
Graphviz binaries; rendering needs them and is not used by the prototype.
