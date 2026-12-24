"""Model calls with a disk cache and a spending limit. The judge and the generator use it."""

import json
import os
import tempfile
import threading
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from percolate import ids
from percolate.config import ROOT, TokenPrice
from percolate.types import DurationSource, ModelUsage, Stopwatch

KEY_NAME = "ANTHROPIC_API_KEY"


class ModelCallError(RuntimeError):
    """The run cannot go on: no key, no network, rate limit exhausted or too much spent."""


@dataclass(frozen=True)
class Call:
    text: str
    stop_reason: str
    usage: ModelUsage
    key: str
    cache_hit: bool
    duration_s: float  # of the last attempt only (D-023)
    duration_source: DurationSource


def api_key() -> str | None:
    """The key from the environment or from .env. Never log what this returns."""
    if key := os.environ.get(KEY_NAME):
        return key
    env = ROOT / ".env"
    for line in env.read_text(encoding="utf-8").splitlines() if env.exists() else ():
        name, _, value = line.partition("=")
        if name.strip() == KEY_NAME and (key := value.strip(" '\"")):
            return key
    return None


class ModelCalls:
    """One per run. Thread-safe, and holds nothing that could change an answer."""

    def __init__(
        self,
        folder: Path,
        prices: Mapping[str, TokenPrice],
        *,
        max_spend_usd: float,
        max_retries: int,
        stopwatch: Stopwatch,
        client: Any = None,
    ) -> None:
        self._folder = folder
        self._prices = prices
        self._max_spend = max_spend_usd
        self._max_retries = max_retries
        self._stopwatch = stopwatch
        self._client = client
        self._lock = threading.Lock()
        self._key_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._reserved = 0.0
        self.spent_usd = 0.0
        self.live = 0
        self.cached = 0

    def call(self, request: dict[str, Any], attempt: int = 1) -> Call:
        """Send one request body, or return the stored answer to it.

        A second attempt at the same request has its own entry, or it would get the first
        answer back.
        """
        key = ids.cache_key(request if attempt == 1 else {**request, "attempt": attempt})
        path = self._folder / key[:2] / f"{key}.json"
        with self._lock:
            key_lock = self._key_locks[key]
        with key_lock:  # two threads never pay for the same request
            hit = path.exists()
            entry = _read(path) if hit else self._fetch(request, path)
        with self._lock:
            self.cached += hit
        response = entry["response"]
        texts = [block["text"] for block in response["content"] if block["type"] == "text"]
        with self._stopwatch.measure() as lap:
            pass
        fixed = lap.source == "fixed"
        return Call(
            text=texts[-1] if texts else "",
            stop_reason=response["stop_reason"],
            usage=self._usage(request["model"], response),
            key=key,
            cache_hit=hit,
            duration_s=lap.seconds if fixed else entry["duration_s"],
            duration_source="fixed" if fixed else "replayed" if hit else "live",
        )

    def _fetch(self, request: dict[str, Any], path: Path) -> dict[str, Any]:
        import anthropic  # takes half a second, and a fully cached run never needs it

        client = self._connect()
        price = self._prices[request["model"]]
        # A token is at least one character, so this is more than the call can cost.
        most = len(json.dumps(request)) * price.input + request["max_tokens"] * price.output
        self._reserve(most / 1e6)
        cost = 0.0
        try:
            raw = client.messages.with_raw_response.create(**request)
            try:
                response = _checked(raw.json())
            except (ValueError, KeyError, TypeError) as error:
                raise ModelCallError("the API sent a reply that is not a message") from error
            usage = self._usage(request["model"], response)
            cost = (usage.input_tokens * price.input + usage.output_tokens * price.output) / 1e6
        except anthropic.APIError as error:
            raise ModelCallError(f"{type(error).__name__}: {error}") from error
        finally:
            with self._lock:
                self._reserved -= most / 1e6
                self.spent_usd += cost
                self.live += cost > 0
        entry = {
            "request": request,
            "response": response,
            "duration_s": raw.elapsed.total_seconds(),
            "retries": int(raw.http_request.headers.get("x-stainless-retry-count", 0)),
        }
        _write(path, entry)
        return entry

    def _reserve(self, usd: float) -> None:
        with self._lock:
            if self.spent_usd + self._reserved + usd > self._max_spend:
                raise ModelCallError(
                    f"spending limit reached: ${self.spent_usd:.2f} spent, and the next call "
                    f"could pass ${self._max_spend:g} (max_spend_usd). Finished calls are cached."
                )
            self._reserved += usd

    def _connect(self) -> Any:
        import anthropic

        with self._lock:
            if self._client is None:
                key = api_key()
                if key is None:
                    raise ModelCallError(f"{KEY_NAME} is not set, see `percolate doctor`")
                self._client = anthropic.Anthropic(api_key=key, max_retries=self._max_retries)
            return self._client

    @staticmethod
    def _usage(model: str, response: dict[str, Any]) -> ModelUsage:
        usage = response["usage"]
        return ModelUsage(
            model=model, input_tokens=usage["input_tokens"], output_tokens=usage["output_tokens"]
        )


def _checked(response: Any) -> dict[str, Any]:
    """The response, or an error if it lacks a part that is read later."""
    usage = response["usage"]
    numbers = [usage["input_tokens"], usage["output_tokens"]]
    names = [response["stop_reason"], *(block["type"] for block in response["content"])]
    if not all(isinstance(n, int) for n in numbers) or not all(isinstance(n, str) for n in names):
        raise TypeError("a part of the response has the wrong type")
    return response


def _read(path: Path) -> dict[str, Any]:
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
        _checked(entry["response"])
        float(entry["duration_s"])
    except (ValueError, KeyError, TypeError) as error:
        raise ModelCallError(
            f"damaged cache entry {path}. Delete it to make this call again."
        ) from error
    return entry


def _write(path: Path, entry: dict[str, Any]) -> None:
    """Write through a temporary file, so that an interrupted run leaves no half entry."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    ) as file:
        json.dump(entry, file, ensure_ascii=False)
    os.replace(file.name, path)
