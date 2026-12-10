"""Embedding cache for the evaluation: record vectors once, replay them without AWS.

The cassette hash of a model request covers the retrieved excerpts, so a replay must retrieve
exactly the same chunks as the recording. ``CachedEmbeddings`` stores every vector it computes
(corpus chunks and guest queries) in one JSON file per embedding model, as base64 float32, and
always returns the stored float32 values, so recording and replay see identical vectors.
"""

import base64
import hashlib
import json
import struct
import threading
from pathlib import Path
from typing import Any

from agent.providers.embeddings import EmbeddingError, EmbeddingProvider, InputType

KEY_CHARS = 24


class EmbeddingCacheMissError(EmbeddingError):
    """Replay asked for a text that was never recorded."""


def cache_path(cassette_dir: Path, model_id: str) -> Path:
    safe = "".join(char if char.isalnum() or char in "-_." else "_" for char in model_id)
    return cassette_dir / "embeddings" / f"{safe}.json"


def _key(input_type: InputType, text: str) -> str:
    return hashlib.sha256(f"{input_type}\n{text}".encode()).hexdigest()[:KEY_CHARS]


def _encode(vector: list[float]) -> str:
    return base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode("ascii")


def _decode(data: str) -> list[float]:
    raw = base64.b64decode(data)
    return list(struct.unpack(f"<{len(raw) // 4}f", raw))


class CachedEmbeddings:
    """An ``EmbeddingProvider`` backed by a vector file.

    With ``inner`` set, a text missing from the cache is embedded and stored (record mode);
    without it, a missing text raises ``EmbeddingCacheMissError`` (replay mode).
    """

    def __init__(
        self,
        path: Path,
        *,
        inner: EmbeddingProvider | None = None,
        model_id: str | None = None,
        name: str | None = None,
        dimension: int | None = None,
    ) -> None:
        self.path = path
        self.inner = inner
        self._lock = threading.Lock()
        self._dirty = False
        data: dict[str, Any] = (
            json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        )
        self.vectors: dict[str, str] = dict(data.get("vectors", {}))
        source = inner
        self.name = source.name if source else (name or data.get("provider", "cache"))
        self.model_id = source.model_id if source else (model_id or data.get("model_id", ""))
        self.dimension = source.dimension if source else (dimension or data.get("dimension", 0))
        if not self.model_id or not self.dimension:
            raise EmbeddingCacheMissError(
                f"no embedding cache at {path}: record it first (make eval-record)"
            )

    def embed(self, texts: list[str], input_type: InputType) -> list[list[float]]:
        keys = [_key(input_type, text) for text in texts]
        with self._lock:
            missing = [(k, t) for k, t in zip(keys, texts, strict=True) if k not in self.vectors]
        if missing:
            if self.inner is None:
                raise EmbeddingCacheMissError(
                    f"{len(missing)} text(s) not in the embedding cache {self.path.name}: "
                    "record again (make eval-record)"
                )
            vectors = self.inner.embed([text for _, text in missing], input_type)
            with self._lock:
                for (key, _), vector in zip(missing, vectors, strict=True):
                    self.vectors[key] = _encode(vector)
                self._dirty = True
        with self._lock:
            return [_decode(self.vectors[key]) for key in keys]

    def save(self) -> None:
        """Write the file if new vectors were recorded (keys sorted: stable diffs)."""
        with self._lock:
            if not self._dirty:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "provider": self.name,
                "model_id": self.model_id,
                "dimension": self.dimension,
                "vectors": dict(sorted(self.vectors.items())),
            }
            self.path.write_text(json.dumps(data, indent=0) + "\n", encoding="utf-8")
            self._dirty = False
