"""Pinned E5 encoder shared by the indexing command and the query worker."""

from hashlib import file_digest
from pathlib import Path

import numpy as np
from onnxruntime import InferenceSession, SessionOptions  # type: ignore[import-untyped]
from tokenizers import Tokenizer

MODEL = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
VERSION = f"{MODEL}@{REVISION}:onnx-mean-v1"
ASSET_HASHES = {
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    "model.onnx": "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
}
DIMENSIONS = 384


class Encoder:
    def __init__(self, directory: Path) -> None:
        for filename, expected in ASSET_HASHES.items():
            with (directory / filename).open("rb") as asset:
                if file_digest(asset, "sha256").hexdigest() != expected:
                    raise ValueError("Unexpected E5 asset checksum")
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512)
        options = SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = InferenceSession(
            str(directory / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
        )

    def encode(self, text: str, *, query: bool) -> str:
        data = self.tokenizer.encode(("query: " if query else "passage: ") + text)
        tensors = {
            "input_ids": np.asarray([data.ids], dtype=np.int64),
            "attention_mask": np.asarray([data.attention_mask], dtype=np.int64),
            "token_type_ids": np.asarray([data.type_ids], dtype=np.int64),
        }
        output = self.session.run(
            None, {x.name: tensors[x.name] for x in self.session.get_inputs()}
        )
        hidden = np.asarray(output[0])
        mask = tensors["attention_mask"][..., None]
        if hidden.shape != (1, len(data.ids), DIMENSIONS):
            raise ValueError("Unexpected E5 output dimensions")
        embedding = (hidden * mask).sum(axis=1)[0] / mask.sum()
        norm = float(np.linalg.norm(embedding))
        if not 0 < norm < float("inf"):
            raise ValueError("Invalid embedding norm")
        return "[" + ",".join(str(float(value / norm)) for value in embedding) + "]"
