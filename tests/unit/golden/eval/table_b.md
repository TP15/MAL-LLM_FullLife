**Table B. MITRE techniques T1–T5: ExPerT per judge, model progress (b − a) and method gain (c − b)**

| Technique | Generator | Judge | Metric | a: ER 2025 output | b: historical prompt | c: copilot | b − a | c − b | n (b/c) | F1 ER 2025 published (calibration) |
|---|---|---|---|---|---|---|---|---|---|---|
| T1 T1189 Drive-by Compromise | fake fake-main | fake-a | F1 | 0.07 | 0.07 | 0.05 | +0.00 | -0.02 | 1/1 | 0.72 |
| T1 T1189 Drive-by Compromise | fake fake-main | fake-b | F1 | 0.15 | 0.15 | 0.12 | +0.00 | -0.03 | 1/1 | 0.72 |
| T1 T1189 Drive-by Compromise | fake fake-main | fake-c | F1 | 0.07 | 0.07 | 0.05 | +0.00 | -0.02 | 1/1 | 0.72 |
| T1 T1189 Drive-by Compromise | fake fake-main | sign agreement | F1 | – | – | – | 0 3/3 | − 3/3 | – | 0.72 |
| T1 T1189 Drive-by Compromise | fake fake-main | fake-a | Precision | 0.07 | 0.07 | 0.03 | +0.00 | -0.04 | 1/1 | – |
| T1 T1189 Drive-by Compromise | fake fake-main | fake-b | Precision | 0.16 | 0.16 | 0.08 | +0.00 | -0.08 | 1/1 | – |
| T1 T1189 Drive-by Compromise | fake fake-main | fake-c | Precision | 0.07 | 0.07 | 0.03 | +0.00 | -0.04 | 1/1 | – |
| T1 T1189 Drive-by Compromise | fake fake-main | sign agreement | Precision | – | – | – | 0 3/3 | − 3/3 | – | – |
| T1 T1189 Drive-by Compromise | fake fake-main | fake-a | Recall | 0.06 | 0.06 | 0.08 | +0.00 | +0.02 | 1/1 | – |
| T1 T1189 Drive-by Compromise | fake fake-main | fake-b | Recall | 0.15 | 0.15 | 0.21 | +0.00 | +0.06 | 1/1 | – |
| T1 T1189 Drive-by Compromise | fake fake-main | fake-c | Recall | 0.06 | 0.06 | 0.08 | +0.00 | +0.02 | 1/1 | – |
| T1 T1189 Drive-by Compromise | fake fake-main | sign agreement | Recall | – | – | – | 0 3/3 | + 3/3 | – | – |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | fake-a | F1 | 0.04 | 0.04 | 0.03 | +0.00 | -0.02 | 1/1 | 0.57 |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | fake-b | F1 | 0.44 | 0.44 | 0.37 | +0.00 | -0.07 | 1/1 | 0.57 |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | fake-c | F1 | 0.00 | 0.00 | 0.00 | +0.00 | +0.00 | 1/1 | 0.57 |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | sign agreement | F1 | – | – | – | 0 3/3 | − 2/3 | – | 0.57 |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | fake-a | Precision | 0.06 | 0.06 | 0.02 | +0.00 | -0.03 | 1/1 | – |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | fake-b | Precision | 0.56 | 0.56 | 0.29 | +0.00 | -0.27 | 1/1 | – |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | fake-c | Precision | 0.00 | 0.00 | 0.00 | +0.00 | +0.00 | 1/1 | – |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | sign agreement | Precision | – | – | – | 0 3/3 | − 2/3 | – | – |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | fake-a | Recall | 0.04 | 0.04 | 0.04 | +0.00 | +0.00 | 1/1 | – |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | fake-b | Recall | 0.37 | 0.37 | 0.52 | +0.00 | +0.15 | 1/1 | – |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | fake-c | Recall | 0.00 | 0.00 | 0.00 | +0.00 | +0.00 | 1/1 | – |
| T2 T1190 Exploit Public-Facing Application | fake fake-main | sign agreement | Recall | – | – | – | 0 3/3 | 0 2/3 | – | – |
| T3 T0862 Supply Chain Compromise | fake fake-main | fake-a | F1 | 0.03 | 0.03 | 0.01 | +0.00 | -0.01 | 1/1 | 0.70 |
| T3 T0862 Supply Chain Compromise | fake fake-main | fake-b | F1 | 0.18 | 0.18 | 0.10 | +0.00 | -0.08 | 1/1 | 0.70 |
| T3 T0862 Supply Chain Compromise | fake fake-main | fake-c | F1 | 0.03 | 0.03 | 0.01 | +0.00 | -0.01 | 1/1 | 0.70 |
| T3 T0862 Supply Chain Compromise | fake fake-main | sign agreement | F1 | – | – | – | 0 3/3 | − 3/3 | – | 0.70 |
| T3 T0862 Supply Chain Compromise | fake fake-main | fake-a | Precision | 0.02 | 0.02 | 0.01 | +0.00 | -0.01 | 1/1 | – |
| T3 T0862 Supply Chain Compromise | fake fake-main | fake-b | Precision | 0.11 | 0.11 | 0.06 | +0.00 | -0.06 | 1/1 | – |
| T3 T0862 Supply Chain Compromise | fake fake-main | fake-c | Precision | 0.02 | 0.02 | 0.01 | +0.00 | -0.01 | 1/1 | – |
| T3 T0862 Supply Chain Compromise | fake fake-main | sign agreement | Precision | – | – | – | 0 3/3 | − 3/3 | – | – |
| T3 T0862 Supply Chain Compromise | fake fake-main | fake-a | Recall | 0.06 | 0.06 | 0.06 | +0.00 | +0.00 | 1/1 | – |
| T3 T0862 Supply Chain Compromise | fake fake-main | fake-b | Recall | 0.39 | 0.39 | 0.44 | +0.00 | +0.06 | 1/1 | – |
| T3 T0862 Supply Chain Compromise | fake fake-main | fake-c | Recall | 0.06 | 0.06 | 0.06 | +0.00 | +0.00 | 1/1 | – |
| T3 T0862 Supply Chain Compromise | fake fake-main | sign agreement | Recall | – | – | – | 0 3/3 | 0 2/3 | – | – |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | fake-a | F1 | 0.03 | 0.03 | 0.12 | +0.00 | +0.09 | 1/1 | 0.76 |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | fake-b | F1 | 0.08 | 0.08 | 0.14 | +0.00 | +0.05 | 1/1 | 0.76 |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | fake-c | F1 | 0.03 | 0.03 | 0.10 | +0.00 | +0.07 | 1/1 | 0.76 |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | sign agreement | F1 | – | – | – | 0 3/3 | + 3/3 | – | 0.76 |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | fake-a | Precision | 0.03 | 0.03 | 0.09 | +0.00 | +0.06 | 1/1 | – |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | fake-b | Precision | 0.09 | 0.09 | 0.10 | +0.00 | +0.01 | 1/1 | – |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | fake-c | Precision | 0.03 | 0.03 | 0.07 | +0.00 | +0.05 | 1/1 | – |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | sign agreement | Precision | – | – | – | 0 3/3 | + 3/3 | – | – |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | fake-a | Recall | 0.03 | 0.03 | 0.19 | +0.00 | +0.16 | 1/1 | – |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | fake-b | Recall | 0.08 | 0.08 | 0.22 | +0.00 | +0.14 | 1/1 | – |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | fake-c | Recall | 0.03 | 0.03 | 0.16 | +0.00 | +0.14 | 1/1 | – |
| T4 T1566.001 Phishing: Spearphishing Attachment | fake fake-main | sign agreement | Recall | – | – | – | 0 3/3 | + 3/3 | – | – |
| T5 T1133 External Remote Services | fake fake-main | fake-a | F1 | 0.00 | 0.00 | 0.06 | +0.00 | +0.06 | 1/1 | 0.50 |
| T5 T1133 External Remote Services | fake fake-main | fake-b | F1 | 0.25 | 0.25 | 0.26 | +0.00 | +0.01 | 1/1 | 0.50 |
| T5 T1133 External Remote Services | fake fake-main | fake-c | F1 | 0.00 | 0.00 | 0.04 | +0.00 | +0.04 | 1/1 | 0.50 |
| T5 T1133 External Remote Services | fake fake-main | sign agreement | F1 | – | – | – | 0 3/3 | + 3/3 | – | 0.50 |
| T5 T1133 External Remote Services | fake fake-main | fake-a | Precision | 0.00 | 0.00 | 0.04 | +0.00 | +0.04 | 1/1 | – |
| T5 T1133 External Remote Services | fake fake-main | fake-b | Precision | 0.30 | 0.30 | 0.20 | +0.00 | -0.10 | 1/1 | – |
| T5 T1133 External Remote Services | fake fake-main | fake-c | Precision | 0.00 | 0.00 | 0.03 | +0.00 | +0.03 | 1/1 | – |
| T5 T1133 External Remote Services | fake fake-main | sign agreement | Precision | – | – | – | 0 3/3 | + 2/3 | – | – |
| T5 T1133 External Remote Services | fake fake-main | fake-a | Recall | 0.00 | 0.00 | 0.08 | +0.00 | +0.08 | 1/1 | – |
| T5 T1133 External Remote Services | fake fake-main | fake-b | Recall | 0.22 | 0.22 | 0.38 | +0.00 | +0.16 | 1/1 | – |
| T5 T1133 External Remote Services | fake fake-main | fake-c | Recall | 0.00 | 0.00 | 0.05 | +0.00 | +0.05 | 1/1 | – |
| T5 T1133 External Remote Services | fake fake-main | sign agreement | Recall | – | – | – | 0 3/3 | + 3/3 | – | – |

_Experiment A-SEM; manifest <hash>; commit 0000000000000000000000000000000000000000._  
_Experiment A-CAL; manifest <hash>; commit 0000000000000000000000000000000000000000._  
_a: the stored ER 2025 output scored by the same judge (A-CAL); b: the historical MAL-LLM prompt (baseline) with the generator of the row; c: the stage-1 copilot with the same generator (A-SEM)._  
_Every value is one judge's: median [range] over the repetitions. Absolute F1 is not comparable between judges (each extracts its own aspects), only within a judge; b − a and c − b are differences of the medians within a judge. Precision and recall are reported separately._  
_Sign agreement: the sign the judges of the other families agree on (k of n), in parentheses all judges if they differ; the judge of the generator's own family is a bias measure only (D-043). No alpha on the aspect level is used as a quality criterion._  
_F1 ER 2025 published: Table 2 of ER 2025 (other judge procedure) - calibration of a only, not a comparison row._
