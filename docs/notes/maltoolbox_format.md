# mal-toolbox: language loading, instance model format, attack graph

*Findings from the installed library (WP4 M1, ADR D-007). Pinned version: `mal-toolbox==2.11.0`.*

## 1. Compiling a language

mal-toolbox ships a Python MAL compiler (tree-sitter grammar + analyser):

```python
from maltoolbox.language.compiler import MalCompiler
from maltoolbox.language import LanguageGraph

spec = MalCompiler().compile("language.mal")  # -> language specification (dict, "langspec" format)
graph = LanguageGraph(spec)  # assets, attack steps, associations with inheritance
```

Observations:

* `MalCompiler.compile` takes a **file path** (includes are resolved relative to it). The prototype
  writes the source into a private temporary directory per call.
* Semantic errors raise `malAnalyzerException` with messages such as
  `Field 'b' not defined for asset 'A'` / `Line 4: ...`.
* **Syntax errors do not raise**: tree-sitter recovers silently. The prototype therefore checks
  `PARSER.parse(source).root_node.has_error` first (see [mal_validator.md](mal_validator.md)).
* Importing `maltoolbox` creates `logs/` in the working directory unless `MALTOOLBOX_CONFIG` points
  to a configuration; [`maltoolbox_env.py`](../../src/mal_copilot/validators/maltoolbox_env.py) handles this.
* Inherited steps appear in `graph.assets[T].attack_steps`; `asset.associations` maps every usable
  field name (including inherited ones) to the association; `association.left_field` /
  `right_field` carry `fieldname`, `asset`, `minimum`, `maximum` (`None` = unbounded).

## 2. Instance model format

`Model.to_dict()` / `Model.save_to_file("x.json")` produce (excerpt of the demo model in
`cases/demo/expected/instance_model.json`):

```json
{
  "metadata": {"name": "instance", "langID": "org.mal-lang.webshoplang", "langVersion": "1.0.0",
               "malVersion": "0.1.0-SNAPSHOT", "MAL-Toolbox Version": "2.11.0", "info": "..."},
  "assets": {
    "3": {"name": "db-server", "type": "DatabaseServer",
          "defenses": {"patched": 0.0},
          "extras": {"display_name": "Database server", "source_component": "c-db-server"},
          "associated_assets": {"credentials": {"5": "cred-admin"}, "networks": {"0": "office-lan"},
                                "storedData": {"6": "customer-db"}}},
    "6": {"name": "customer-db", "type": "Data", "defenses": {"encrypted": 0.0},
          "extras": {"display_name": "Customer database", "source_component": "c-customer-db"},
          "associated_assets": {"host": {"3": "db-server"}}}
  }
}
```

* Keys of `assets` are numeric IDs (strings in JSON). The prototype uses `name` = instance slug.
* Defense values are probabilities of being enabled; the prototype writes `1.0` / `0.0`.
* `extras` is free metadata – used for the display name and the inventory component.
* Associations are stored from **both** ends (`db-server.storedData` and `customer-db.host`).
  [`convert.py`](../../src/mal_copilot/stages/stage2_instance/convert.py) de-duplicates them when
  reading the model back into an `InstanceSpec`.
* `ModelAsset.add_associated_assets` validates field existence, endpoint type and the upper bound
  of the multiplicity, but not lower bounds or abstract types – the conformance checker covers those.

## 3. Attack graph

```python
from maltoolbox.attackgraph import AttackGraph

ag = AttackGraph(graph, model)
for node in ag.nodes.values():
    node.full_name  # "db-server:compromise"
    node.type  # "or" | "and" | "defense" | "exist" | "notExist"
    node.ttc  # TTC expression dict, e.g. {"type": "function", "name": "Exponential", "arguments": [0.1]}
    node.children, node.parents, node.model_asset
```

Defense nodes carry the model's defense value as `Bernoulli(p)` TTC and have the attack steps they
protect as children. The stage-3 engine builds on these nodes ([simulation_engine.md](simulation_engine.md)).
