# Decisions

Why this project is built the way it is, one page for each choice that would be expensive to change.
Each says what it costs.

- [1. Permissions come from the source systems, with the data](0001-permissions-come-from-the-source.md)
- [2. The lakehouse is a Python package, and notebooks only call it](0002-spark-code-in-a-package.md)
- [3. The model writes queries, in a language that cannot do harm](0003-a-small-query-language.md)
- [4. The search filters by reader first and then ranks exactly](0004-rank-only-what-the-person-may-read.md)
- [5. An answer is a list of claims, and code checks each one](0005-every-claim-has-a-quote.md)
- [6. A loop of our own on the Messages API](0006-our-own-loop-on-the-messages-api.md)
- [7. Each publication is a new graph beside the live one](0007-each-publication-is-a-new-graph.md)
- [8. Documents are read by rules or by a language model, and checked the same way](0008-reading-with-rules-and-with-a-model.md)
- [9. Connectors run in a container, not in Fabric](0009-connectors-run-outside-fabric.md)
- [10. Reports use the same readers as the graph](0010-reports-use-the-same-readers.md)
