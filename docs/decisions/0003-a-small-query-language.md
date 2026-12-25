# 3. The model writes queries, in a language that cannot do harm

2026-12-23

"Which customers of our two largest account teams wait for a feature that slipped twice?" fits no
prepared query. So the model has to write some. But a query from a model that has read a customer's
e-mail is a query from a stranger, and FalkorDB has no security per row that would hold it.

**Decision.** The model writes a part of Cypher: match, filter, count, sort. A parser of our
own reads it, checks every label, edge and property against the ontology, and writes the query
again from what it understood, with a condition on the readers of every node and every edge. What
the parser does not understand is not run. The API signs in to the database as a user who can only
run read-only queries, and each passage is compared with the caller's groups once more in Python.

**Consequences.** Nothing depends on the model behaving. Cypher it knows but we do not offer
(`UNION`, `UNWIND`, `CALL`) costs a round, because the error message explains what to write
instead. The rule is tested with random people and queries against a plain Python model of it, and
a changed guard was shown to fail these tests.

Checking takes time. A quarter of the work behind a page was checking the same queries again, so a query
of our own code is now checked once and remembered. One from the model is checked every time.

A set of fixed tools would have been safer still and is what the brief of a customer uses. It would
answer only the questions somebody thought of.
