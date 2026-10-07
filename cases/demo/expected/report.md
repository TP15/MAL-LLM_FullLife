# Attack simulation: from a phishing e-mail to the exfiltration of customer data

## Summary

In the baseline configuration the external phisher exfiltrates the customer database within the time horizon with a probability of 99.6 %; the mean time to compromise is 4.95 time units (median 4.53 time units).

## Findings

The dominant attack path (67.8 % of the successful iterations) starts with the phishing e-mail to alice, reuses her stolen password on laptop-alice and then uses the administrator credentials cached in the laptop's memory to log in to db-server. The path exists because cached credentials are modelled explicitly and because the admin account is valid on both machines. [D-003, D-007, D-002]

The remaining successful iterations (32.2 %) bypass the credentials and exploit the unpatched db-server directly from the office LAN, which the attacker is assumed to reach remotely. [D-008, D-009]

## Effect of the defense variants

Multi-factor authentication on all accounts (variant mfa_everywhere) changes the success probability by -27.1 percentage points and the mean time to compromise by +1.91 time units; only the exploitation of db-server remains. [D-010]

Patching db-server promptly (variant patched_db_server) changes the success probability by only -0.8 percentage points, because the credential path through laptop-alice stays open. Both measures together would be needed to close the identified paths. [D-011]

## Limitations

The time-to-compromise values are estimates derived from the incident report (Q-001), and the external payment provider is not represented in the instance model (Q-002), so attacks through it are not covered.

## Appendix A - Simulation metrics (computed deterministically)

| Variant | Target | P(success) | Mean TTC | Median | P10 | P90 | Δ P(success) |
|---|---|---|---|---|---|---|---|
| baseline | `inst:customer-db.exfiltrate` | 99.6 % | 4.95 time units | 4.53 time units | 1.86 time units | 8.77 time units | - |
| mfa_everywhere | `inst:customer-db.exfiltrate` | 72.5 % | 6.86 time units | 6.41 time units | 2.06 time units | 12.38 time units | -27.1 percentage points |
| patched_db_server | `inst:customer-db.exfiltrate` | 98.8 % | 5.76 time units | 5.31 time units | 2.43 time units | 9.81 time units | -0.8 percentage points |

## Appendix B - Frequent attack paths and linked design decisions

### `inst:customer-db.exfiltrate`
- *baseline*, 67.8 %: inst:alice.receivePhishing → inst:alice.clickLink → inst:cred-alice.steal → inst:cred-alice.use → inst:laptop-alice.authenticate → inst:laptop-alice.login → inst:laptop-alice.compromise → inst:cred-admin.steal → inst:cred-admin.use → inst:db-server.authenticate → inst:db-server.login → inst:db-server.compromise → inst:customer-db.read → inst:customer-db.exfiltrate (decisions: D-001, D-002, D-003, D-004, D-005, D-006, D-007, D-008, D-010, D-011)
- *baseline*, 32.2 %: inst:office-lan.access → inst:db-server.connect → inst:db-server.exploitVulnerability → inst:db-server.compromise → inst:customer-db.read → inst:customer-db.exfiltrate (decisions: D-001, D-002, D-003, D-005, D-008, D-009, D-011)
- *mfa_everywhere*, 100.0 %: inst:office-lan.access → inst:db-server.connect → inst:db-server.exploitVulnerability → inst:db-server.compromise → inst:customer-db.read → inst:customer-db.exfiltrate (decisions: D-001, D-002, D-003, D-005, D-008, D-009, D-011)
- *patched_db_server*, 100.0 %: inst:alice.receivePhishing → inst:alice.clickLink → inst:cred-alice.steal → inst:cred-alice.use → inst:laptop-alice.authenticate → inst:laptop-alice.login → inst:laptop-alice.compromise → inst:cred-admin.steal → inst:cred-admin.use → inst:db-server.authenticate → inst:db-server.login → inst:db-server.compromise → inst:customer-db.read → inst:customer-db.exfiltrate (decisions: D-001, D-002, D-003, D-004, D-005, D-006, D-007, D-008, D-010, D-011)

## Appendix C - Cited design decisions

- **D-002** [dsl] A login requires a network connection and usable credentials; defenses guard AND steps. — Logins over the office network need both a connection and valid credentials, so login is an AND step over the connection and an OR step 'authenticate' that any credential satisfies. Because MAL defenses only block AND steps, exploitation, phishing success, credential use and data read are AND steps guarded by their defense.
- **D-003** [dsl] Credentials cached on a machine are a separate association. — Lateral movement in the report happens by extracting cached administrator credentials; a dedicated CredentialCache association makes this explicit and allows removing the cache as a mitigation.
- **D-007** [instance] Account admin (cred-admin) modelled as Credentials — A single Credentials asset represents the admin account; it is valid on the laptop and the database server and cached in the laptop's memory.
- **D-008** [instance] Database server (db-server) modelled as DatabaseServer — Modelled as DatabaseServer with patched disabled, because updates are installed manually and the incident mentions a known remote vulnerability.
- **D-009** [simulation] Simulation setting for office-lan — The attacker is assumed to reach the office LAN remotely, as the incident report describes logins over the office network after the phishing.
- **D-010** [simulation] Simulation setting for mfa_everywhere — Answers question (a): MFA is enabled on both accounts that appear on attack paths.
- **D-011** [simulation] Simulation setting for patched_db_server — Answers question (b): prompt patching removes the remote exploitation of the database server.
