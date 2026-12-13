"""Pinned E5 encoder shared by the indexing command and the query worker."""

from functools import lru_cache
from hashlib import file_digest
from pathlib import Path
from threading import Lock

import numpy as np
from onnxruntime import InferenceSession, SessionOptions  # type: ignore[import-untyped]
from tokenizers import Tokenizer

from balagh.knowledge.model import MODEL as MODEL
from balagh.knowledge.model import REVISION as REVISION
from balagh.knowledge.model import VERSION as VERSION

ASSET_HASHES = {
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    "model.onnx": "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
}
DIMENSIONS = 384
MAX_TOKENS = 512
BATCH_SIZE = 8


class Encoder:
    def __init__(self, directory: Path) -> None:
        for filename, expected in ASSET_HASHES.items():
            with (directory / filename).open("rb") as asset:
                if file_digest(asset, "sha256").hexdigest() != expected:
                    raise ValueError("Unexpected E5 asset checksum")
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.no_truncation()
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        options = SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = InferenceSession(
            str(directory / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
        )

    def passage_tokens(self, text: str) -> int:
        return len(self.tokenizer.encode("passage: " + text).ids)

    def encode(self, text: str, *, query: bool) -> str:
        return self.encode_many([text], query=query)[0]

    def encode_many(self, texts: list[str], *, query: bool = False) -> list[str]:
        prefix = "query: " if query else "passage: "
        embeddings: list[str] = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = self.tokenizer.encode_batch(
                [prefix + text for text in texts[start : start + BATCH_SIZE]]
            )
            length = len(batch[0].ids)
            if length > MAX_TOKENS:
                raise ValueError("E5 input exceeds its 512-token limit")
            tensors = {
                "input_ids": np.asarray([data.ids for data in batch], dtype=np.int64),
                "attention_mask": np.asarray(
                    [data.attention_mask for data in batch], dtype=np.int64
                ),
                "token_type_ids": np.asarray([data.type_ids for data in batch], dtype=np.int64),
            }
            output = self.session.run(
                None, {x.name: tensors[x.name] for x in self.session.get_inputs()}
            )
            hidden = np.asarray(output[0])
            mask = tensors["attention_mask"][..., None]
            if hidden.shape != (len(batch), length, DIMENSIONS):
                raise ValueError("Unexpected E5 output dimensions")
            pooled = (hidden * mask).sum(axis=1) / mask.sum(axis=1)
            for embedding in pooled:
                norm = float(np.linalg.norm(embedding))
                if not 0 < norm < float("inf"):
                    raise ValueError("Invalid embedding norm")
                embeddings.append(
                    "[" + ",".join(str(float(value / norm)) for value in embedding) + "]"
                )
        return embeddings


_model_lock = Lock()
_cached = lru_cache(maxsize=1)(Encoder)


def shared(directory: Path) -> Encoder:
    with _model_lock:
        return _cached(directory)
