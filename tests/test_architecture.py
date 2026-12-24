"""Rules the repo must keep. Each rule is also run on code that breaks it."""

from pathlib import Path

import arch_rules as rules
import pytest

ROOT = Path(__file__).parent.parent
SRC = ROOT / "src"
RULES = [rules.wall_clock, rules.hashing, rules.path_isolation, rules.eval_leak, rules.banned_infra]


def module_name(path: Path) -> str:
    """`__init__` stays in the name, so that relative imports resolve from the right level."""
    return ".".join(path.relative_to(SRC).with_suffix("").parts)


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.__name__)
def test_repo_keeps_the_rule(rule):
    files = sorted(SRC.rglob("*.py"))
    assert files
    assert [v for f in files for v in rule(f.read_text(encoding="utf-8"), module_name(f))] == []


BROKEN = [
    (rules.wall_clock, "percolate.runner", "import time\ntime.time()"),
    (rules.wall_clock, "percolate.runner", "import time as t\nt.perf_counter()"),
    (rules.wall_clock, "percolate.runner", "from time import monotonic"),
    (rules.wall_clock, "percolate.runner", "from datetime import datetime\ndatetime.now()"),
    (rules.wall_clock, "percolate.runner", "import datetime\ndatetime.datetime.utcnow()"),
    (rules.wall_clock, "percolate.runner", "import datetime as dt\nf = dt.datetime.now"),
    (rules.wall_clock, "percolate.runner", "from datetime import date\ndate.today()"),
    (rules.wall_clock, "percolate.runner", "import time\ntime.thread_time()"),
    (
        rules.wall_clock,
        "percolate.runner",
        "import datetime\ndatetime.date.today()\ndef f():\n    from datetime import datetime",
    ),
    (rules.hashing, "percolate.decide", "import hashlib"),
    (rules.hashing, "percolate.decide", "from hashlib import sha256"),
    (rules.path_isolation, "percolate.push.pipeline", "from percolate.pull import cron"),
    (rules.path_isolation, "percolate.push.pipeline", "from ..pull.cron import run"),
    (rules.path_isolation, "percolate.push.__init__", "from ..pull import cron"),
    (rules.path_isolation, "percolate.push.pipeline", "from percolate.fakes import FakeJudge"),
    (rules.path_isolation, "percolate.pull.cron", "from percolate import types\ntypes.Judge"),
    (rules.path_isolation, "percolate.pull.cron", "import percolate.push.embed"),
    (rules.path_isolation, "percolate.pull.cron", "from percolate.types import Judge"),
    (rules.path_isolation, "percolate.push.pipeline", "from percolate.judge import judge"),
    (rules.eval_leak, "percolate.push.calibrate", "from percolate.eval import metrics"),
    (rules.eval_leak, "percolate.monitors.__init__", "from ..eval.labels import load_labels"),
    (rules.eval_leak, "percolate.cli", "from percolate.eval.pool import load"),
    (rules.eval_leak, "percolate.runner", "open('labels.jsonl')"),
    (rules.banned_infra, "percolate.push.pipeline", "import redis"),
    (rules.banned_infra, "percolate.push.pipeline", "from kafka.consumer import KafkaConsumer"),
]


@pytest.mark.parametrize(("rule", "module", "source"), BROKEN)
def test_rule_catches_a_violation(rule, module, source):
    assert rule(source, module)


ALLOWED = [
    (rules.wall_clock, "percolate.clock", "import time\ntime.time()"),
    (rules.wall_clock, "percolate.runner", "from datetime import datetime\ndatetime.max"),
    (rules.hashing, "percolate.ids", "import hashlib"),
    (rules.path_isolation, "percolate.runner", "from percolate import push, pull"),
    (rules.eval_leak, "percolate.cli", "from percolate.eval import metrics"),
    (rules.eval_leak, "percolate.eval.labels", "open('labels.jsonl')"),
]


@pytest.mark.parametrize(("rule", "module", "source"), ALLOWED)
def test_rule_allows_the_legitimate_case(rule, module, source):
    assert rule(source, module) == []


def test_dependencies():
    assert rules.banned_dependencies((ROOT / "pyproject.toml").read_text(encoding="utf-8")) == []
    bad = '[project]\ndependencies = ["qdrant-client>=1", "celery[redis]"]'
    bad += '\n[project.optional-dependencies]\nfast = ["redis"]'
    assert len(rules.banned_dependencies(bad)) == 3
