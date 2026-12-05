"""Built-in quantitative evaluation (WP7, experiments Q1-Q10 of the paper).

An evaluation is a batch of ordinary runs plus scoring jobs. Runs use the same copilots, validators
and LCO as a normal run; only the configuration (provider, context mode, repair budget, retrieval)
and the automatic gate approval (``approved_by: "eval-auto"``) differ. Every number of a result
table is computed by code in this package from stored runs and stored judge answers.
"""
