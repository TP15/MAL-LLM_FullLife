**Table C. Lifecycle cases: probe adherence, validity and reference agreement per context mode (B-ADH)**

| Case | Condition | Probes held | Stages passed | Type agreement | Links P | Links R | Defense states P | Defense states R | Config J | Input tokens | n |
|---|---|---|---|---|---|---|---|---|---|---|---|
| L1 | full | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 13797 | 2 |
| L1 | no_decisions | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 11131 | 2 |
| L1 | artifact_only | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 8087 | 2 |
| L1 | H1: full − artifact_only | +0.00 vs. range 0.00: not met | – | – | – | – | – | – | – | – | – |
| L1 | H2: full − no_decisions | +0.00 | – | – | – | – | – | – | – | – | – |

_Experiment B-ADH; manifest <hash>; commit 0000000000000000000000000000000000000000._  
_Stage 1 is the reference language with the case's reference decisions in every unit (D-079). Probes held: share of applicable probes that hold; stages passed: share of units whose three stages and report passed their validators; reference agreement of stages 2 and 3 against the case references (types, links and defense states precision/recall, config = mean Jaccard of entry points, targets and variant defenses); median [range] over repetitions._  
_H1 (pre-registered): full exceeds artifact_only by more than the larger range of the two conditions. H2: full − no_decisions is the contribution of the recorded design decisions._  
_Pre-registered: H1: in every case L1-L3 the median probe adherence (held share) with full exceeds that with artifact_only by more than the range of the repetitions of both conditions._  
_Pre-registered: H2: no_decisions lies between artifact_only and full; the difference full - no_decisions is the contribution of the recorded design decisions._  
_Pre-registered: H3: full does not lower validity (stages passed) or reference agreement (type agreement, links, defense states, config) compared with artifact_only._  
_Pre-registered: Reporting rule: probes that hold in about 100 % of the artifact_only units are reported (marked as non-discriminating), not removed._  
_Probes are drafts (not frozen); values are preliminary (B-ADH pilot)._
