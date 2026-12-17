"""Built-in quantitative evaluation (WP7; the paper's six use cases A-SYN, A-ROLE, A-SEM, A-CAL, B-ADH,
B-OVR, D-079).

An evaluation is a batch of ordinary runs plus scoring jobs. Runs use the same copilots, validators
and LCO as a normal run; only the configuration (provider, context mode, repair budget, retrieval)
and the automatic gate approval (``approved_by: "eval-auto"``) differ. Every number of a result
table is computed by code in this package from stored runs and stored judge answers.
"""
