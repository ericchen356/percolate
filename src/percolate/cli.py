"""The `percolate` command: the levers described in docs/AGENT_WORKFLOW.md §3.1."""

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from percolate import doctor as doctor_checks
from percolate import explain as explaining
from percolate import ids, ledger, rundir, runner
from percolate import invariants as run_invariants
from percolate.config import DEFAULT_CONFIG, FAKES, ROOT, load_config
from percolate.eval import blind
from percolate.eval import compare as comparing
from percolate.eval import crossover as crossing
from percolate.eval import fit as fitting
from percolate.eval import intervals as spacing
from percolate.eval import judge_check as checking
from percolate.eval import label_sheet as sheets
from percolate.eval import rankers as ranking
from percolate.eval import report as reporting
from percolate.eval import stories as telling
from percolate.eval import sweep as sweeping
from percolate.eval import timing as timings
from percolate.eval.labels import load_labels
from percolate.eval.split import freeze_split as freezing
from percolate.eval.split import load_split
from percolate.judge.cache import ModelCallError
from percolate.monitors.generate import Seed
from percolate.stream.replay import load_monitors, load_pages
from percolate.types import PathName

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)


@app.callback()
def utf8_output() -> None:
    """Page text may hold any character, and a Windows pipe defaults to a legacy code page."""
    for stream in (sys.stdout, sys.stderr):
        if reconfigure := getattr(stream, "reconfigure", None):
            reconfigure(encoding="utf-8")


class PathChoice(StrEnum):
    push = "push"
    pull = "pull"
    pull_gated = "pull_gated"
    both = "both"
    gated = "gated"


CHOICES: dict[PathChoice, tuple[PathName, ...]] = {
    PathChoice.push: ("push",),
    PathChoice.pull: ("pull",),
    PathChoice.pull_gated: ("pull_gated",),
    PathChoice.both: runner.ALL_PATHS,
    PathChoice.gated: ("push", "pull_gated"),
}


def _load(path: Path) -> rundir.Run:
    try:
        return rundir.load(path)
    except FileNotFoundError as error:
        typer.echo(f"{path} is not a run directory: {error.filename} is missing", err=True)
        raise typer.Exit(2) from None
    except ValidationError as error:
        typer.echo(f"{path} was made by another version: {error}", err=True)
        raise typer.Exit(2) from None


@contextmanager
def _model_errors() -> Iterator[None]:
    """Show a failed model call as one line. The run stops: it never becomes a verdict."""
    try:
        yield
    except ModelCallError as error:
        typer.echo(f"stopped: {error}", err=True)
        raise typer.Exit(1) from None


def _fixture(relative: Path) -> Path:
    folder = ROOT / relative
    if not (folder / "pages.jsonl").exists():
        typer.echo(f"no fixture at {folder}", err=True)
        raise typer.Exit(2)
    return folder


@app.command()
def replay(
    fixture: Annotated[str, typer.Option(help="Folder under paths.fixtures.")] = "tiny",
    path: Annotated[
        PathChoice, typer.Option(help="both = all three, gated = push and pull_gated.")
    ] = (PathChoice.both),
    out: Annotated[Path, typer.Option(help="Run directory to write.")] = Path("runs/dev"),
    config_file: Annotated[Path, typer.Option("--config")] = DEFAULT_CONFIG,
    overlay: Annotated[
        list[Path] | None,
        typer.Option(help="YAML that replaces single values of the config. Can be repeated."),
    ] = None,
    interval: Annotated[
        float | None, typer.Option(min=1, help="Minutes between two searches of a monitor.")
    ] = None,
    fakes: Annotated[
        bool, typer.Option("--fakes", help="Use a fake for every stage: no key, no models.")
    ] = False,
    warm_up: Annotated[
        bool, typer.Option("--warm-up", help="First make the judge calls in parallel. Same result.")
    ] = False,
) -> None:
    """Replay a fixture on the simulated clock and write a run directory."""
    overlays = [*([FAKES] if fakes else []), *(overlay or [])]
    overrides = {"pull": {"interval_minutes": interval}} if interval is not None else None
    config = load_config(config_file, overlay=overlays, overrides=overrides)
    relative = config.paths.fixtures / fixture
    folder = _fixture(relative)
    pages = load_pages(folder / "pages.jsonl")
    monitors = load_monitors(folder / "monitors.jsonl")
    with _model_errors():
        result = runner.replay(pages, monitors, config, CHOICES[path], warm_up=warm_up)
    rundir.save(result, config, relative.as_posix(), out)
    typer.echo(f"{len(pages)} page versions, {len(monitors)} monitors -> {out}")
    for name, counts in result.summary["paths"].items():
        typer.echo(
            f"  {name:<10} {counts['events_ingested']} changes, "
            f"{counts['events_dropped']} dropped, {counts['alerts']} alerts"
        )
    calls = result.summary["model_calls"]
    if calls["live"] or calls["cached"]:
        typer.echo(
            f"  model calls: {calls['live']} live (${calls['spent_usd']:.4f}), "
            f"{calls['cached']} from the cache"
        )
    typer.echo(f"  finished in {result.summary['wall_s']:.1f} s")


@app.command()
def explain(
    key: Annotated[str, typer.Argument(help="Event, alert, story or monitor ID, or a prefix.")],
    run: Annotated[Path, typer.Option(help="Run directory.")] = Path("runs/dev"),
    monitor: Annotated[
        str | None, typer.Option(help="With an event ID: what happened for this monitor.")
    ] = None,
) -> None:
    """Show why something matched, or why it did not."""
    text = explaining.explain(_load(run), key, monitor)
    if text is None:
        typer.echo(f"{key} does not name anything in {run}", err=True)
        raise typer.Exit(1)
    typer.echo(text)


@app.command()
def invariants(run: Path) -> None:
    """Check the properties every run must have."""
    checks = run_invariants.check_run(_load(run))
    for check in checks:
        typer.echo(f"{'FAIL' if check.problems else 'ok  '}  {check.name}")
        for problem in check.problems[:10]:
            typer.echo(f"        {problem}")
    failed = sum(bool(check.problems) for check in checks)
    typer.echo(f"invariants: {f'{failed} FAILED' if failed else 'PASS'}")
    raise typer.Exit(1 if failed else 0)


@app.command()
def compare(
    runs: Annotated[list[Path], typer.Argument(help="One or two run directories.")],
    search_price: Annotated[
        float | None, typer.Option(help="Re-price the saved run with this search price.")
    ] = None,
    misses: Annotated[
        bool, typer.Option(help="List labelled news without an alert, on dev monitors.")
    ] = False,
    heldout: Annotated[
        bool, typer.Option("--heldout", help="Score the held-out monitors. Not while tuning.")
    ] = False,
) -> None:
    """Print the push-vs-pull table. Recall and precision are those of the dev monitors."""
    options = {"search_price": search_price, "show_misses": misses}
    side = "heldout" if heldout else "dev"
    reports = [comparing.report(_load(run), side=side, **options) for run in runs]
    typer.echo("\n\n".join(reports))


@app.command()
def calibrate(
    run: Annotated[Path, typer.Argument(help="A run of all paths made with rerank.tau 0.")],
    scorer: Annotated[
        str, typer.Option(help="Fit the gate for this scorer: cross_encoder or similarity.")
    ] = "cross_encoder",
    min_score: Annotated[
        list[float] | None,
        typer.Option(help="Fit for this similarity cut, at or above the run's. Can be repeated."),
    ] = None,
    write: Annotated[
        bool, typer.Option("--write", help="Write the curve to configs/calibration/.")
    ] = False,
) -> None:
    """Fit the calibrator and choose tau, on dev monitors only."""
    loaded = _load(run)
    config = loaded.config
    if scorer == "cross_encoder" and config.rerank.scorer != scorer:
        typer.echo(f"{run} holds no cross-encoder scores", err=True)
        raise typer.Exit(2)
    rerank = config.rerank.model_copy(update={"scorer": scorer})
    target = config.rerank.recall_target
    cuts = min_score or [config.match.min_score]
    if min(cuts) < config.match.min_score or (write and len(cuts) > 1):
        typer.echo(f"one cut to write, none below {config.match.min_score:g} of the run", err=True)
        raise typer.Exit(2)
    fitted = None
    for cut in cuts:
        match = config.match.model_copy(update={"min_score": cut})
        chosen = replace(
            loaded, config=config.model_copy(update={"rerank": rerank, "match": match})
        )
        try:
            data = fitting.collect(chosen)
            fitted = fitting.fit(data, chosen, target)
        except ValueError as error:
            typer.echo(f"min_score {cut:g}: {error}", err=True)
            if len(cuts) > 1:
                continue  # a strict similarity cut may lose too much news for the target
            raise typer.Exit(2) from None
        typer.echo(fitting.report(data, fitted, target) + "\n")
    if fitted is None:
        raise typer.Exit(2)
    if write:
        path = ROOT / config.rerank.calibration.parent / f"{scorer}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        text = fitted.model_dump_json(indent=2) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")
        typer.echo(f"-> {path.relative_to(ROOT)}. Now set rerank.tau to {fitted.tau}.")


@app.command()
def rankers(
    run: Annotated[Path, typer.Argument(help="A blind-labelled run made with rerank.tau 0.")],
    candidates: Annotated[Path, typer.Option(help="YAML with the rankers to compare.")] = Path(
        "configs/rankers.yaml"
    ),
    only: Annotated[
        list[str] | None, typer.Option(help="Only these rankers, the first as the base.")
    ] = None,
) -> None:
    """Compare rankers for the gate: how many pages each must pass to keep the wanted news."""
    loaded = _load(run)
    try:
        found = ranking.pages(loaded)
        listed = ranking.read(ROOT / candidates, loaded.config, only)
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from None
    folder = _fixture(Path(loaded.summary["fixture"]))
    monitors = {m.monitor_id: m for m in load_monitors(folder / "monitors.jsonl")}
    _, items = runner.judge_and_events(load_pages(folder / "pages.jsonl"), loaded.config)
    events = {event_id: item.event for event_id, item in items.items()}
    done = [ranking.Ranking("e5 similarity", [page.similarity for page in found], 0, 0.0)]
    for name, config in listed.items():
        watch = runner.build_stopwatch(config)
        reranker = runner.build_reranker(config, watch)
        reads = config.rerank.reads
        done.insert(
            len(done) - 1, ranking.rank(name, found, monitors, events, reranker, reads, watch)
        )
        typer.echo(f"{name}: {done[-2].seconds:.0f} s", err=True)
    typer.echo(ranking.report(loaded, found, done))


@app.command()
def search(
    query: Annotated[str, typer.Argument(help="A monitor query.")],
    example: Annotated[
        list[str] | None, typer.Option(help="An example headline. Can be repeated.")
    ] = None,
    fixture: Annotated[str, typer.Option(help="Folder under paths.fixtures.")] = "tiny",
    at: Annotated[
        str | None, typer.Option(help="Search as of this ISO time. Default: the last page.")
    ] = None,
    k: Annotated[int, typer.Option("-k", help="Number of results.")] = 10,
    fakes: Annotated[bool, typer.Option("--fakes", help="Use a fake for every stage.")] = False,
) -> None:
    """Show what pull's document search returns for a query."""
    config = load_config(overlay=FAKES if fakes else None)
    pages = load_pages(_fixture(config.paths.fixtures / fixture) / "pages.jsonl")
    when = datetime.fromisoformat(at) if at else None
    if when is not None and when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    for hit, event in runner.search(pages, config, [query, *(example or [])], when, k):
        seen = f"{event.time_seen:%m-%d %H:%M}"
        typer.echo(f"{hit.score:.4f}  {event.event_id[:12]}  {seen}  {event.title}")


@app.command()
def judge(
    monitor: Annotated[str, typer.Argument(help="Monitor ID.")],
    page: Annotated[str, typer.Argument(help="Page key in the fixture.")],
    sent: Annotated[
        list[str] | None, typer.Option(help="A fact already sent. Can be repeated.")
    ] = None,
    fixture: Annotated[str, typer.Option(help="Folder under paths.fixtures.")] = "tiny",
    fakes: Annotated[bool, typer.Option("--fakes", help="Use the fake judge.")] = False,
) -> None:
    """Judge one page for one monitor."""
    config = load_config(overlay=FAKES if fakes else None)
    folder = _fixture(config.paths.fixtures / fixture)
    monitors = {m.monitor_id: m for m in load_monitors(folder / "monitors.jsonl")}
    pages = load_pages(folder / "pages.jsonl")
    known = {p.key: ids.event_id(p.url, ids.content_hash(p.title, p.text)) for p in pages}
    if monitor not in monitors or page not in known:
        typer.echo(f"no such monitor or page in {folder}", err=True)
        raise typer.Exit(2)
    types = {m: monitors[m].mtype for m in monitors}
    if load_split(folder, types, config.eval.dev_fraction, config.seed)[monitor] == "heldout":
        typer.echo(f"warning: {monitor} is held out. Do not tune anything on this.", err=True)
    with _model_errors():
        verdict = runner.judge(pages, config, monitors[monitor], known[page], tuple(sent or ()))
    if verdict is None:
        typer.echo("dropped at ingest: nothing new in this page version")
        return
    outcome = "no alert: " + ", ".join(verdict.failed_checks) if verdict.failed_checks else "ALERT"
    typer.echo(f"{outcome} (confidence {verdict.confidence:.2f}, {verdict.model})")
    typer.echo(verdict.reason)
    for fact in verdict.facts:
        typer.echo(f"- {fact}")


@app.command("judge-check")
def judge_check(
    monitor: Annotated[
        list[str] | None, typer.Option(help="Only these monitors. Default: all dev monitors.")
    ] = None,
    effort: Annotated[
        str | None, typer.Option(help="Try another judge.effort: low, medium or high.")
    ] = None,
    fixture: Annotated[str, typer.Option(help="Folder under paths.fixtures.")] = "tiny",
    show_all: Annotated[bool, typer.Option("--all", help="Show the correct rows too.")] = False,
    fakes: Annotated[bool, typer.Option("--fakes", help="Use the fake judge.")] = False,
) -> None:
    """Score the judge on the labelled rows of dev monitors. Held-out monitors are refused."""
    overrides = {"judge": {"effort": effort}} if effort else None
    config = load_config(overlay=FAKES if fakes else None, overrides=overrides)
    folder = _fixture(config.paths.fixtures / fixture)
    known = {m.monitor_id: m for m in load_monitors(folder / "monitors.jsonl")}
    types = {m: known[m].mtype for m in known}
    split = load_split(folder, types, config.eval.dev_fraction, config.seed)
    if unknown := sorted(set(monitor or ()) - set(known)):
        typer.echo(f"no such monitor: {', '.join(unknown)}", err=True)
        raise typer.Exit(2)
    chosen = monitor or [m for m, side in split.items() if side == "dev"]
    stage, events = runner.judge_and_events(load_pages(folder / "pages.jsonl"), config)
    try:
        with _model_errors():
            rows = checking.check(
                load_labels(folder) or [],
                {event_id: item.event for event_id, item in events.items()},
                {m: known[m] for m in chosen},
                split,
                stage,
                config.judge.concurrency,
            )
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from None
    if not rows:
        typer.echo("no labelled rows for these monitors")
        return
    typer.echo(checking.report(rows, config.prices, show_all=show_all))


@app.command("label-sheet")
def label_sheet(
    run: Annotated[Path, typer.Argument(help="A run made with rerank.tau 0.")],
    out: Annotated[Path, typer.Option(help="Folder for the two sheets.")] = Path("runs"),
) -> None:
    """Write the fixture's labels as text for a person to check. Prints no label."""
    for path in sheets.write(_load(run), out):
        typer.echo(f"-> {path}")


@app.command("blind-label")
def blind_label(
    runs: Annotated[list[Path], typer.Argument(help="Runs on the same fixture.")],
) -> None:
    """Label the alerted pages of the monitors that every path ran, without showing the path."""
    loaded = [_load(run) for run in runs]
    config = load_config()  # the labeller and the spending limit do not belong to a run
    folder = _fixture(Path(loaded[0].summary["fixture"]))
    fixtures = {_fixture(Path(run.summary["fixture"])) for run in loaded}
    if len({(f / "pages.jsonl").read_bytes() for f in fixtures}) > 1:
        typer.echo("the runs are on different pages", err=True)
        raise typer.Exit(2)
    shared = set.intersection(*(comparing.View(run).shared for run in loaded))
    chosen = blind.pairs(loaded, shared, config.eval.blind.controls, config.seed)
    calls = runner.build_model_calls(config, runner.build_stopwatch(config), purpose="blind")
    _, events = runner.judge_and_events(load_pages(folder / "pages.jsonl"), loaded[0].config)
    with _model_errors():
        labels = blind.label(
            chosen,
            {m.monitor_id: m for m in load_monitors(folder / "monitors.jsonl")},
            {event_id: item.event for event_id, item in events.items()},
            config.eval.blind,
            calls,
            config.judge.concurrency,
        )
    for run in loaded:
        blind.save(labels, run.folder)
    for alerted, name in ((True, "alerted"), (False, "turned down by the judge")):
        mine = [x for x in labels if x.alerted == alerted]
        typer.echo(f"{sum(x.wanted for x in mine)} of {len(mine)} pages {name} are wanted")
    news = {(x.monitor_id, x.news) for x in labels if x.wanted and x.alerted}
    failed = sum(x.reason == blind.NO_ANSWER for x in labels)
    typer.echo(
        f"{len(news)} pieces of news for {len(shared)} monitors; {failed} pages without a usable "
        f"answer, counted as not wanted; model calls: "
        f"{calls.live} live (${calls.spent_usd:.4f}), {calls.cached} from the cache"
    )


@app.command()
def stories(
    runs: Annotated[list[Path], typer.Argument(help="Runs to compare, the first as the base.")],
    labels: Annotated[Path, typer.Option(help="The run whose blind labels name the events.")],
    ask: Annotated[
        bool, typer.Option("--ask", help="Let a model say whether each later page adds something.")
    ] = False,
) -> None:
    """Compare groupings into stories: news lost, and alerts about news already told."""
    config = load_config()
    source = _load(labels)
    loaded = [_load(run) for run in runs]
    try:
        covered, news = telling.read_labels(source)
        rows = [
            (run, telling.outcome(run, path, covered, news, config.prices))
            for run in loaded
            for path in run.summary["paths"]
        ]
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from None
    if not ask:
        typer.echo(telling.report([(run.name, result, None) for run, result in rows]))
        return
    folder = _fixture(Path(source.summary["fixture"]))
    monitors = {m.monitor_id: m for m in load_monitors(folder / "monitors.jsonl")}
    _, items = runner.judge_and_events(load_pages(folder / "pages.jsonl"), source.config)
    events = {event_id: item.event for event_id, item in items.items()}
    calls = runner.build_model_calls(config, runner.build_stopwatch(config), purpose="blind")
    with _model_errors():
        answers = [
            telling.label(
                result.later, monitors, events, config.eval.blind, calls, config.judge.concurrency
            )
            for _, result in rows
        ]
    for run in loaded:
        mine = [
            x
            for (other, _), found in zip(rows, answers, strict=True)
            if other is run
            for x in found
        ]
        telling.save(mine, run)
    typer.echo(
        telling.report([(run.name, x, a) for (run, x), a in zip(rows, answers, strict=True)])
    )
    typer.echo(
        telling.intervals(
            [(run.name, x, a) for (run, x), a in zip(rows, answers, strict=True)],
            covered,
            bootstrap_samples=config.eval.bootstrap_samples,
            confidence=config.eval.confidence,
            seed=config.seed,
        )
    )
    failed = sum(x.adds is None for found in answers for x in found)
    typer.echo(
        f"{failed} pages without a usable answer; model calls: {calls.live} live "
        f"(${calls.spent_usd:.4f}), {calls.cached} from the cache"
    )


@app.command()
def report(
    run: Annotated[Path, typer.Argument(help="A run directory.")],
    ablation: Annotated[
        Path | None, typer.Option(help="The same run with the gate on the similarity alone.")
    ] = None,
    pool: Annotated[
        Path | None,
        typer.Option(help="Score recall on the monitors of this push run with a looser gate."),
    ] = None,
    out: Annotated[
        Path | None, typer.Option(help="Folder for e1.md and e1.png. Default: the run.")
    ] = None,
) -> None:
    """Write the E1 table and chart."""
    folder = out or run
    folder.mkdir(parents=True, exist_ok=True)
    prices = load_config().prices  # prices are applied after the run
    try:
        against = _load(pool) if pool else None
        result = reporting.collect(_load(run), prices, against)
        other = reporting.collect(_load(ablation), prices, against) if ablation else None
        text = reporting.markdown(result, other, "e1.png")
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from None
    (folder / "e1.md").write_text(text, encoding="utf-8", newline="\n")
    reporting.draw(result, folder / "e1.png")
    typer.echo(f"-> {folder / 'e1.md'}, {folder / 'e1.png'}")


@app.command()
def sweep(
    run: Annotated[Path, typer.Argument(help="A run of push and gated pull.")],
    sampled: Annotated[
        bool, typer.Option("--sampled", help="At the change rate of the run, not of the feed.")
    ] = False,
) -> None:
    """Show from how many monitors push costs less than gated pull."""
    try:
        factor = 1 if sampled else None
        typer.echo(sweeping.report(_load(run), load_config(), factor))  # today's prices
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from None


@app.command()
def intervals(
    runs: Annotated[
        list[Path], typer.Argument(help="A run with push, then replays of gated pull.")
    ],
    labels: Annotated[Path, typer.Option(help="The run whose blind labels name the news.")],
    whole_feed: Annotated[
        list[Path] | None,
        typer.Option(help="A replay with limits divided like the news. Can be repeated."),
    ] = None,
) -> None:
    """Show what gated pull reads, finds and costs at other intervals, against push."""
    base, *others = [_load(run) for run in runs]
    whole = [_load(run) for run in whole_feed or ()]
    try:
        typer.echo(spacing.report(base, others, whole, _load(labels), load_config()))
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from None


@app.command()
def crossover(
    base: Annotated[Path, typer.Argument(help="A run of push and gated pull.")],
    runs: Annotated[
        list[Path], typer.Argument(help="Replays of gated pull with limits divided like the news.")
    ],
    labels: Annotated[Path, typer.Option(help="The run whose blind labels name the news.")],
    out: Annotated[Path, typer.Option(help="Where the chart goes.")],
) -> None:
    """Draw what push and each way of pulling find and cost, and print the numbers."""
    if out.suffix != ".png":
        raise typer.BadParameter("--out has to be a .png file")
    try:
        result = crossing.collect(
            _load(base), [_load(r) for r in runs], _load(labels), load_config()
        )
        typer.echo(crossing.markdown(result))
        crossing.draw(result, out)
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from None
    typer.echo(f"-> {out}")


@app.command()
def timing(
    run: Annotated[Path, typer.Argument(help="A run, for its pages, monitors and settings.")],
) -> None:
    """Time a search and a lookup over growing indexes. Close other programs first."""
    try:
        typer.echo(timings.report(_load(run), load_config()))
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from None


@app.command("generate-monitors")
def generate_monitors(
    seeds: Annotated[Path, typer.Argument(help="JSONL with the title and time_seen of news.")],
    out: Annotated[Path, typer.Argument(help="Where to write the monitors, as JSONL.")],
    created_at: Annotated[
        str, typer.Option(help="ISO time. After every seed and before the replay starts.")
    ],
    count: Annotated[int, typer.Option(help="Number of monitors.", min=1)] = 20,
) -> None:
    """Write monitors from news headlines with an LLM."""
    config = load_config()
    when = datetime.fromisoformat(created_at)
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    rows = [Seed.model_validate_json(line) for line in ledger.read_lines(seeds)]
    try:
        with _model_errors():
            found, calls = runner.generate_monitors(rows, count, when, config)
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from None
    out.parent.mkdir(parents=True, exist_ok=True)
    ledger.dump(found.monitors, out)
    for monitor in found.monitors:
        typer.echo(f"{monitor.mtype:<9}  {monitor.query}")
    for title, reason in found.rejected:
        typer.echo(f"rejected   {title}: {reason}")
    typer.echo(
        f"{len(found.monitors)} of {count} monitors -> {out}; model calls: {calls.live} live "
        f"(${calls.spent_usd:.4f}), {calls.cached} from the cache"
    )
    if len(found.monitors) < count:
        typer.echo("not enough usable seeds", err=True)
        raise typer.Exit(1)


@app.command("freeze-split")
def freeze_split(
    fixture: Annotated[str, typer.Option(help="Folder under paths.fixtures.")] = "tiny",
) -> None:
    """Add new monitors to the fixture's dev / held-out split. Nobody already in it moves."""
    config = load_config()
    folder = _fixture(config.paths.fixtures / fixture)
    types = {m.monitor_id: m.mtype for m in load_monitors(folder / "monitors.jsonl")}
    split = freezing(folder, types, config.eval.dev_fraction, config.seed)
    dev = sum(side == "dev" for side in split.values())
    typer.echo(f"{dev} dev and {len(split) - dev} held-out monitors -> {folder / 'split.json'}")


@app.command()
def doctor() -> None:
    """Check that this machine can run the configured pipeline."""
    findings = doctor_checks.diagnose()
    for finding in findings:
        typer.echo(f"{finding.status:<4}  {finding.text}")
    raise typer.Exit(1 if any(f.status == "fail" for f in findings) else 0)


if __name__ == "__main__":
    app()
