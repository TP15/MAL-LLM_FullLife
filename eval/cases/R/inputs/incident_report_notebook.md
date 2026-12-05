Generate a MAL (Meta Attack Language) model definition for the following Website.


# Cybersecurity Incident Report

**Incident ID:** IR-2025-0427
**Generated on:** 2025-05-15
**Reported by:** Security Operations Center (SOC)
**Category:** Infrastructure Threat Modeling

## System Overview

The affected infrastructure consists of interconnected components modeled in the Infrastructure category:

* **Gateways:** External-facing components that regulate entry to internal machines.
* **Machines:** Compute units capable of authentication and connection activities.
* **Operators:** Human users capable of launching social engineering attacks.
* **Credentials:** Authentication secrets shared between operators and machines.

## Threat Scenario Summary

An external Operator executed a successful phishing campaign against internal personnel, resulting in the extraction of Credentials. The stolen credentials were then used to gain unauthorized login access to several Machines. From there, lateral movement was observed via internal linking mechanisms.

## Attack Path Breakdown

### Phishing Launch

The attacker (Operator) initiated `launchPhishing`, resulting in `phishingHit`.

Based on simulation parameters:

* `phishingHit` has a 10% exponential probability per attempt.

### Credential Compromise

The `phishingHit` led to successful extract of Credentials.

### Machine Access

The attacker used the compromised Credentials to trigger `login` on a Machine.

* Each Machine uses `login` to allow entry.

### Lateral Movement

With entry established, the attacker used `link` capability to move between Machines through the internal network (Gateway → Machine).

## Associations Observed

* Gateways connected to multiple Machines via `LinkAccess`.
* Machines and Operators shared Credentials via `AuthData` relationships.
* No anomalies were detected in the Gateway itself, suggesting direct compromise was avoided.

## Risk Assessment

| Asset      | Risk Level | Exploited Technique            | Observed Impact                |
| :--------- | :--------- | :----------------------------- | :----------------------------- |
| Operator   | Medium     | Phishing (Social Engineering)  | Credential theft               |
| Credentials| High       | Unauthorized extraction        | Privilege escalation           |
| Machine    | High       | Login with stolen credentials  | Data access & persistence      |
| Gateway    | Low        | No direct access observed      | Used for lateral movement      |

## Mitigation Recommendations

* Enforce MFA for all Machine login attempts.
* Conduct phishing awareness training for all Operators.
* Rotate credentials and monitor for abnormal `link` behavior.
* Segment internal networks to restrict Gateway-based lateral movement.
