"""Embeddings and cross-encoder scores on disk, each with the time it took (D-028).

All paths and later runs get the same values. A stored result adds its original duration to the
caller's lap, so the path that runs second does not look faster (D-008).
"""

import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal, NamedTuple

import numpy as np

from percolate import ids
from percolate.config import Embed, Rerank
from percolate.types import Embedder, Lap, Reranker, Stopwatch, Vectors

KEYS_PER_QUERY = 500  # SQLite limits the number of parameters


class Entry(NamedTuple):
    value: bytes
    seconds: float


class ResultStore:
    """`compute` gets the missing items in one batch, and their time is shared out evenly."""

    def __init__(self, path: Path | None, stopwatch: Stopwatch) -> None:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path or ":memory:", isolation_level=None, timeout=60)
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS results "
            "(key TEXT PRIMARY KEY, value BLOB, seconds REAL) WITHOUT ROWID"
        )
        self._stopwatch = stopwatch

    def fetch(
        self,
        items: Sequence[dict[str, Any]],
        compute: Callable[[list[int]], list[bytes]],
        lap: Lap | None,
    ) -> list[bytes]:
        keys = [ids.cache_key(item) for item in items]
        known = self._read(keys)
        missing = {key: row for row, key in enumerate(keys) if key not in known}
        if lap is not None:
            lap.replayed_s += sum(known[key].seconds for key in keys if key in known)
        if missing:
            with self._stopwatch.measure() as took:
                values = compute(list(missing.values()))
            share = took.seconds / len(missing)
            fresh = {k: Entry(v, share) for k, v in zip(missing, values, strict=True)}
            self._write(fresh)
            known |= fresh
        return [known[key].value for key in keys]

    def _read(self, keys: Sequence[str]) -> dict[str, Entry]:
        found = {}
        for start in range(0, len(keys), KEYS_PER_QUERY):
            part = keys[start : start + KEYS_PER_QUERY]
            marks = ",".join("?" * len(part))
            rows = self._db.execute(
                f"SELECT key, value, seconds FROM results WHERE key IN ({marks})", part
            )
            found |= {key: Entry(value, seconds) for key, value, seconds in rows}
        return found

    def _write(self, entries: dict[str, Entry]) -> None:
        self._db.execute("BEGIN")
        rows = [(key, *entry) for key, entry in entries.items()]
        self._db.executemany("INSERT OR IGNORE INTO results VALUES (?, ?, ?)", rows)
        self._db.execute("COMMIT")


class StoredEmbedder:
    def __init__(self, inner: Embedder, config: Embed, store: ResultStore) -> None:
        self._inner = inner
        self._dim = config.dim
        self._store = store
        self._made_by = {
            "stage": "embed",
            **config.model_dump(include={"model", "revision", "device"}),
        }

    def embed(
        self, texts: Sequence[str], kind: Literal["query", "passage"], lap: Lap | None = None
    ) -> Vectors:
        def compute(rows: list[int]) -> list[bytes]:
            return [v.tobytes() for v in self._inner.embed([texts[row] for row in rows], kind)]

        items = [{**self._made_by, "kind": kind, "text": text} for text in texts]
        values = self._store.fetch(items, compute, lap)
        return np.frombuffer(b"".join(values), dtype=np.float32).reshape(-1, self._dim)


class StoredReranker:
    def __init__(self, inner: Reranker, config: Rerank, store: ResultStore) -> None:
        self._inner = inner
        self._store = store
        self._made_by = {
            "stage": "rerank",
            **config.model_dump(include={"model", "revision", "device"}),
            # Only when set, so that scores stored before these settings existed stay valid.
            **config.model_dump(include={"dtype", "prompt"}, exclude_defaults=True),
        }

    def score(self, pairs: Sequence[tuple[str, str]], lap: Lap | None = None) -> list[float]:
        def compute(rows: list[int]) -> list[bytes]:
            scores = self._inner.score([pairs[row] for row in rows])
            return [np.float64(score).tobytes() for score in scores]

        items = [{**self._made_by, "pair": list(pair)} for pair in pairs]
        return [float(np.frombuffer(v)[0]) for v in self._store.fetch(items, compute, lap)]
