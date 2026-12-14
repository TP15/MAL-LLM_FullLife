**Table B. MITRE techniques T1–T5: ExPerT F1, model progress and method gain**

| Technique | Generator | a: ER 2025 output | b: historical prompt | c: copilot | b − a (model) | c − b (method) | Content c | Style c | n (b/c) | F1 ER 2025 published (calibration) |
|---|---|---|---|---|---|---|---|---|---|---|
| T1 T1189 Drive-by Compromise | fake | 0.10 (0.07–0.15) | 0.10 (0.07–0.15) | 0.07 (0.05–0.12) | +0.00 | -0.02 | LOW | LOW | 1/1 | 0.72 |
| T2 T1190 Exploit Public-Facing Application | fake | 0.16 (0.00–0.44) | 0.16 (0.00–0.44) | 0.13 (0.00–0.37) | +0.00 | -0.03 | LOW | LOW | 1/1 | 0.57 |
| T3 T0862 Supply Chain Compromise | fake | 0.08 (0.03–0.18) | 0.08 (0.03–0.18) | 0.04 (0.01–0.10) | +0.00 | -0.03 | LOW | LOW | 1/1 | 0.70 |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake | 0.05 (0.03–0.08) | 0.05 (0.03–0.08) | 0.12 (0.10–0.14) | +0.00 | +0.07 | LOW | LOW | 1/1 | 0.76 |
| T5 T1133 External Remote Services | fake | 0.08 (0.00–0.25) | 0.08 (0.00–0.25) | 0.12 (0.04–0.26) | +0.00 | +0.03 | LOW | LOW | 1/1 | 0.50 |

_Experiment Q2; manifest <hash>; commit 0000000000000000000000000000000000000000._  
_a: the stored ER 2025 output scored by the same judges (Q2b); b: the historical MAL-LLM prompt (baseline) with the generator of this row; c: the stage-1 copilot with the same generator._  
_F1: judge-matrix headline (mean of the judges of the other families), median [range] over repetitions, single-judge range in parentheses. b − a and c − b: differences of the medians._  
_F1 ER 2025 published: Table 2 of ER 2025, other judge procedure - for calibrating the judges against a (Q2b) only, not a comparison row._
