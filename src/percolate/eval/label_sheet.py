"""The fixture's labels as text for a person to check, one sheet per side of the split.

The dev sheet also lists unlabelled pairs above the similarity cut, because the calibrator
learns them as irrelevant.
"""

from collections.abc import Mapping
from pathlib import Path

from percolate.eval.compare import View
from percolate.eval.labels import load_labels
from percolate.eval.split import load_split
from percolate.rundir import Run
from percolate.stream.replay import load_pages
from percolate.types import PageVersion


def write(run: Run, folder: Path) -> list[Path]:
    view = View(run)
    pages = {page.key: page for page in load_pages(view.fixture / "pages.jsonl")}
    labels = load_labels(view.fixture) or []
    split = load_split(view.fixture, view.types, run.config.eval.dev_fraction, run.config.seed)
    queries = {str(r.monitor_id): r.query for r in run.records if r.type == "monitor_routed"}
    listed = {(x.label.monitor_id, x.event_id) for x in labels}
    ingested = {r.event_id: r for r in run.records if r.type == "event_ingested"}
    written = []
    for side in ("dev", "heldout"):
        lines = [f"# Fixture labels, {side} monitors", ""]
        if side == "heldout":
            lines += ["Not to be read while tuning.", ""]
        for monitor_id in sorted(m for m in view.types if split[m] == side):
            mine = [x.label for x in labels if x.label.monitor_id == monitor_id]
            missing = [
                ingested[r.event_id]
                for r in run.records
                if side == "dev"
                and r.type == "candidate_scored"
                and r.path == "push"
                and r.monitor_id == monitor_id
                and (monitor_id, str(r.event_id)) not in listed
            ]
            if not mine and not missing:
                continue
            lines += [f"## {queries[monitor_id]}", f"`{monitor_id}`", ""]
            for label in sorted(mine, key=lambda x: (x.label, x.story or "", x.update)):
                news = f", news `{label.story or label.page}` update {label.update}"
                lines.append(
                    f"- [ ] **{label.label}**{news if label.label == 'positive' else ''}: "
                    f"{_page(pages, label.page)}" + (f" ({label.note})" if label.note else "")
                )
            lines += [f"- [ ] unlisted, counts as negative: {r.title}" for r in missing]
            lines.append("")
        path = folder / f"label_check_{side}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
        written.append(path)
    return written


def _page(pages: Mapping[str | None, PageVersion], key: str) -> str:
    page = pages[key]
    return f"`{key}` {page.title} | {' '.join(page.text.split())}"
