"""Checks that this machine can run the configured pipeline. Never prints a secret."""

import os
import sys
from typing import NamedTuple

from percolate.config import ROOT, load_config
from percolate.judge.cache import api_key
from percolate.push import calibrate, embed
from percolate.stream.replay import load_monitors, load_pages


class Finding(NamedTuple):
    status: str  # "ok" | "warn" | "fail"
    text: str


def diagnose() -> list[Finding]:
    findings = []

    def add(ok: bool, good: str, bad: str, *, needed: bool = True) -> None:
        findings.append(Finding("ok", good) if ok else Finding("fail" if needed else "warn", bad))

    version = ".".join(map(str, sys.version_info[:3]))
    add(sys.version_info >= (3, 11), f"Python {version}", f"Python {version}, need 3.11+")
    try:
        config = load_config()
    except (OSError, ValueError) as error:
        return [*findings, Finding("fail", f"configs/default.yaml: {error}")]
    kinds = config.components.model_dump()
    fake = [name for name, kind in kinds.items() if kind == "fake"]
    findings.append(Finding("ok", f"config valid; {len(fake)} of {len(kinds)} stages are fakes"))
    real_judge = kinds["judge"] == "real"
    add(
        api_key() is not None,
        "ANTHROPIC_API_KEY is set",
        "ANTHROPIC_API_KEY is not set (needed once the judge is real)",
        needed=real_judge,
    )
    for stage in (config.embed, config.rerank):
        add(
            embed.is_cached(stage.model, stage.revision),
            f"{stage.model} is cached",
            f"{stage.model} is not cached; the first run downloads it",
            needed=False,
        )
    if kinds["calibrator"] == "real":
        try:
            fitted = calibrate.load(ROOT / config.rerank.calibration, config)
            text = f"calibration fitted on {fitted.fitted_on.get('pairs')} pairs"
            findings.append(Finding("ok", text))
        except ValueError as error:
            findings.append(Finding("fail", str(error)))
    tiny = ROOT / config.paths.fixtures / "tiny"
    try:
        pages, monitors = load_pages(tiny / "pages.jsonl"), load_monitors(tiny / "monitors.jsonl")
        findings.append(
            Finding("ok", f"tiny fixture: {len(pages)} pages, {len(monitors)} monitors")
        )
    except (OSError, ValueError) as error:
        findings.append(Finding("fail", f"tiny fixture: {error}"))
    cache = ROOT / config.paths.cache
    try:
        cache.mkdir(parents=True, exist_ok=True)
        add(os.access(cache, os.W_OK), "cache directory writable", f"cannot write to {cache}")
    except OSError as error:
        findings.append(Finding("fail", f"cache directory: {error}"))
    return findings
