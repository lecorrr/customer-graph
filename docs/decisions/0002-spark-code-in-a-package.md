# 2. The lakehouse is a Python package, and notebooks only call it

2026-12-23

Logic that lives in Fabric notebooks can be tested in Fabric and nowhere else, and two people cannot
review a change to it.

**Decision.** Bronze, silver and gold are the package `customer_lakehouse`, plain PySpark on Delta.
Fabric installs it as a wheel through an environment, and two notebooks of a few lines call `load`
and `publish`. The versions of Spark and Delta are those of Fabric's runtime 2.0.

**Consequences.** All transformations run in the test suite on a laptop, against a company whose
true facts are known. Nothing of Fabric's own is used in them, no `notebookutils` and no shortcuts.
What differs in Fabric is still open until it has run there: the settings of the session, the way
the lakehouse is addressed, and the speed. Spark moves only when Fabric's runtime moves.
