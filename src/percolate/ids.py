"""The only place that hashes. Every ID in the system comes from here."""

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable
from typing import Any


def _digest(kind: str, *parts: Any) -> str:
    # JSON keeps the boundaries between parts, so ("m1", "2x") and ("m12", "x") differ.
    encoded = json.dumps([kind, *parts], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def content_hash(title: str, text: str) -> str:
    """Hash of a page version (D-021). Whitespace-only changes do not count as a change."""
    return _digest("content", _squash(title), _squash(text))


def event_id(url: str, new_hash: str) -> str:
    """A page that returns to an earlier version gets that version's ID and is dropped."""
    return _digest("event", url, new_hash)


def story_id(first_event_id: str) -> str:
    return _digest("story", first_event_id)


def facts_digest(facts: Iterable[str]) -> str:
    return _digest("facts", sorted({_squash(fact).casefold() for fact in facts}))


def alert_id(monitor_id: str, story_id: str, facts_digest: str) -> str:
    return _digest("alert", monitor_id, story_id, facts_digest)


def cache_key(request: dict[str, Any]) -> str:
    """Key of one model call: the whole request body, so no setting can be forgotten (D-020)."""
    return _digest("cache", request)


def config_hash(config: dict[str, Any]) -> str:
    return _digest("config", config)


def stable_bucket(value: str, buckets: int, salt: str = "") -> int:
    """Map a string to 0..buckets-1. Same result in every process, unlike hash()."""
    return int(_digest("bucket", salt, value)[:16], 16) % buckets
