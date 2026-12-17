# Test data

Use disposable application instances and unique run IDs. Keep known-correct seeds separate from changes. Staff.untouched checks original records. Shop checks stock and orders, Workspace checks a single-use invitation and logout, and Directory checks duplicate IDs. The latter three live in evals/src/bugpilot_evals/apps/services.py.

Plan valid, invalid, missing and boundary values from field constraints in data.py. Judge submissions from observable signals in assertions.py. A write without supporting evidence can remain inconclusive. Never count skipped cases as passes. Consult the cleanup field before assuming an inserted record was removed.

Use synthetic accounts only. The local Demo is the integration target. No benchmark needs a customer application or customer data.
