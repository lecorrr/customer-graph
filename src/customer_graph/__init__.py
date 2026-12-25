"""A knowledge graph of a software vendor's customers, and an assistant that answers over it."""

import os

# onnxruntime, which runs the embedding model, reports to Microsoft. It reads this when it is loaded.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
