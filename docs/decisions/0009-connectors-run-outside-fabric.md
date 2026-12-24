# 9. Connectors run in a container, not in Fabric

2026-12-23

Fabric can copy from Salesforce and others itself. What it copies are rows, without the answer to
the question who may read them, and that is half of what is needed here.

**Decision.** The connectors are Python in a Container Apps job, which writes to OneLake as each
system answered. The job then starts Fabric's notebooks, reads new documents in between, and
publishes the graph.

**Consequences.** Permissions arrive with the data, and OCR and calls to the model do not keep a Spark
session waiting. There is one more thing to run and to watch, and there are five connectors to look
after when an API changes. A system that does not answer holds up nobody else: its data stays at the
last state, and the page shows how old that is.
