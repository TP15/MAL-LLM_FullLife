# Attack-graph analysis (mal-toolbox)

Language `org.mal-lang.webshoplang 1.0.0`, model `instance`, mal-toolbox 2.11.0. Qualitative analysis: time-to-compromise is ignored; a step is reachable if the MAL rules allow it at all (OR: one parent; AND: all attack-step parents, no enabled defense, existence conditions met; entry points are assumed).

## Attack graph

| Assets | Nodes | OR steps | AND steps | Defenses | Existence steps | Edges |
|---|---|---|---|---|---|---|
| 7 | 25 | 11 | 8 | 6 | 0 | 28 |

- Entry points (request): `alice:receivePhishing`, `office-lan:access`
- Targets: `customer-db:exfiltrate`
- Enabled defenses: `laptop-alice:patched`
- Uncertain defenses (treated as disabled): –

## Reachability

18 of 19 attack steps are reachable. Plain graph reachability (ignoring AND semantics and defenses) would report 19; over-approximated: `laptop-alice:exploitVulnerability`.

| Blocked AND step | Blocking conditions |
|---|---|
| `laptop-alice:exploitVulnerability` | `laptop-alice:patched` |

## Targets

The witness lists the steps that together realise a target (an attack tree), ordered by depth.

| Target | Reachable | Attack depth | Witness |
|---|---|---|---|
| `customer-db:exfiltrate` | yes | 5 | `office-lan:access`, `db-server:connect`, `db-server:exploitVulnerability`, `db-server:compromise`, `customer-db:read`, `customer-db:exfiltrate` |

## Defenses

Effect of enabling one defense alone:

| Defense | Targets cut off | Attack steps no longer reachable |
|---|---|---|
| `customer-db:encrypted` | `customer-db:exfiltrate` | 2 |
| `alice:securityAwarenessTraining` | – | 10 |
| `cred-alice:mfa` | – | 8 |
| `cred-admin:mfa` | – | 3 |
| `db-server:patched` | – | 1 |

Minimal defense sets that cut off every reachable target (size ≤ 2):

- `customer-db:encrypted`
- `alice:securityAwarenessTraining`, `db-server:patched`
- `cred-admin:mfa`, `db-server:patched`
- `cred-alice:mfa`, `db-server:patched`

## Scenario variants

| Variant | Reachable steps | Reachable targets |
|---|---|---|
| mfa_everywhere | 10 | `customer-db:exfiltrate` |
| patched_db_server | 17 | `customer-db:exfiltrate` |
