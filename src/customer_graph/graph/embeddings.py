"""Turns text into vectors inside this process: no text leaves it and nothing is paid per call."""

import hashlib
import io
import tarfile
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import httpx2
import numpy as np
import onnxruntime
from tokenizers import Padding, Tokenizer, Truncation

MODEL_URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
MODEL_SHA256 = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
FILES = ("model.onnx", "tokenizer.json")
MOST_TOKENS = 256
BATCH = 32


class Embedder(Protocol):
    @property
    def name(self) -> str:
        """Vectors of different models cannot be compared, so the name is kept with them."""

    @property
    def dimensions(self) -> int: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class ModelMissing(Exception):
    """The embedding model is not on this machine, or is not the one we know."""


def download_model(folder: Path) -> None:
    """Fetches the model once and keeps it only if it is exactly the known one."""
    content = httpx2.get(MODEL_URL, timeout=300, follow_redirects=True).raise_for_status().content
    if (found := hashlib.sha256(content).hexdigest()) != MODEL_SHA256:
        raise ModelMissing(f"{MODEL_URL} has the hash {found}, not the known {MODEL_SHA256}")
    folder.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
        for name in FILES:
            member = archive.extractfile(f"onnx/{name}")
            if member is None:
                raise ModelMissing(f"the model archive holds no {name}")
            (folder / name).write_bytes(member.read())


class MiniLm:
    """all-MiniLM-L6-v2, a small English model. 384 numbers per text."""

    name = f"all-MiniLM-L6-v2 {MODEL_SHA256[:8]}"
    dimensions = 384

    def __init__(self, folder: Path, threads: int = 2) -> None:
        for name in FILES:
            if not (folder / name).is_file():
                raise ModelMissing(f"{folder / name} is missing; run 'customer-graph download-model'")
        tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        tokenizer.truncation = Truncation(MOST_TOKENS)
        tokenizer.padding = Padding()
        self._tokenizer = tokenizer.compile()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        self._session = onnxruntime.InferenceSession(
            str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        # Texts of similar length go together, so that little is padded.
        order = sorted(range(len(texts)), key=lambda index: len(texts[index]))
        vectors: list[list[float]] = [[] for _ in texts]
        for start in range(0, len(order), BATCH):
            chosen = order[start : start + BATCH]
            for index, vector in zip(chosen, self._run([texts[i] for i in chosen]), strict=True):
                vectors[index] = vector
        return vectors

    def _run(self, texts: list[str]) -> list[list[float]]:
        encoded = self._tokenizer.encode_batch(texts)
        ids = np.array([item.ids for item in encoded], dtype=np.int64)
        mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)
        inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        tokens = np.asarray(self._session.run(None, inputs)[0])
        weights = mask[:, :, None].astype(np.float32)
        means = (tokens * weights).sum(axis=1) / weights.sum(axis=1)
        unit = means / np.linalg.norm(means, axis=1, keepdims=True)
        rows: list[list[float]] = np.round(unit.astype(np.float64), 6).tolist()
        return rows
