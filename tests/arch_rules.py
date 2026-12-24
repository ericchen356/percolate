"""Checks behind tests/test_architecture.py. Each one returns a list of violations."""

import ast
import tomllib
from collections import defaultdict
from collections.abc import Iterator

WALL_CLOCK = {
    *(f"time.{name}" for name in ("time", "time_ns", "monotonic", "monotonic_ns")),
    *(f"time.{name}" for name in ("perf_counter", "perf_counter_ns", "process_time")),
    *(f"time.{name}" for name in ("process_time_ns", "thread_time", "thread_time_ns")),
    *(f"time.{name}" for name in ("localtime", "gmtime", "ctime", "strftime", "clock_gettime")),
    *(f"datetime.datetime.{name}" for name in ("now", "utcnow", "today")),
    "datetime.date.today",
}
BANNED_INFRA = {
    *("kafka", "aiokafka", "confluent_kafka", "redis", "kubernetes", "celery", "pinecone"),
    *("qdrant_client", "weaviate", "pymilvus", "chromadb", "elasticsearch", "opensearchpy"),
}


def _imports(tree: ast.AST, module: str) -> Iterator[tuple[str, str, str]]:
    """Yield (local name, what it is bound to, full dotted origin) for every import."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                head = alias.name.split(".")[0]
                yield alias.asname or head, alias.name if alias.asname else head, alias.name
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = module.split(".")[: -node.level]
                base = ".".join([*parent, base] if base else parent)
            for alias in node.names:
                origin = f"{base}.{alias.name}"
                yield alias.asname or alias.name, origin, origin


def _origins(source: str, module: str) -> set[str]:
    """Every dotted name that the module imports, or reaches through an import."""
    tree = ast.parse(source)
    bound = defaultdict(set)
    found = set()
    for local, target, origin in _imports(tree, module):
        bound[local].add(target)
        found.add(origin)
    for node in ast.walk(tree):
        if dotted := _dotted(node):
            head, _, rest = dotted.partition(".")
            found |= {f"{target}.{rest}" if rest else target for target in bound[head]}
    return found


def _dotted(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def _within(origin: str, package: str) -> bool:
    return origin == package or origin.startswith(package + ".")


def wall_clock(source: str, module: str) -> list[str]:
    if module == "percolate.clock":
        return []
    found = sorted(_origins(source, module) & WALL_CLOCK)
    return [f"{module} reads the wall clock through {name}" for name in found]


def hashing(source: str, module: str) -> list[str]:
    if module == "percolate.ids":
        return []
    origins = sorted(_origins(source, module))
    return [f"{module} imports {o}; use percolate.ids" for o in origins if _within(o, "hashlib")]


def path_isolation(source: str, module: str) -> list[str]:
    """push/ and pull/ stay apart and leave judging to the shared percolate.decide."""
    banned: list[str] = []
    for side, other in (("push", "pull"), ("pull", "push")):
        if _within(module, f"percolate.{side}"):
            # The fakes include a judge, and runner.py injects every stage.
            shared = ["percolate.judge", "percolate.decide", "percolate.runner", "percolate.fakes"]
            banned = [f"percolate.{other}", *shared, "percolate.types.Judge"]
            banned.append("percolate.types.JudgeRequest")
    origins = sorted(_origins(source, module))
    return [f"{module} imports {o}" for o in origins if any(_within(o, b) for b in banned)]


def eval_leak(source: str, module: str) -> list[str]:
    if _within(module, "percolate.eval"):
        return []
    tree = ast.parse(source)
    banned = "percolate.eval.pool" if module == "percolate.cli" else "percolate.eval"
    origins = sorted(_origins(source, module))
    found = [f"{module} imports {o}" for o in origins if _within(o, banned)]
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "labels.jsonl" in node.value:
                found.append(f"{module} mentions labels.jsonl on line {node.lineno}")
    return found


def banned_infra(source: str, module: str) -> list[str]:
    origins = sorted(_origins(source, module))
    return [f"{module} imports {o}" for o in origins if o.split(".")[0] in BANNED_INFRA]


def banned_dependencies(pyproject: str) -> list[str]:
    data = tomllib.loads(pyproject)
    project = data["project"]
    groups = [project.get("dependencies", []), *data.get("dependency-groups", {}).values()]
    groups += project.get("optional-dependencies", {}).values()
    banned = {name.replace("_", "-") for name in BANNED_INFRA}
    found = []
    for requirement in (r for group in groups for r in group):
        name = requirement.lower().replace("_", "-")
        if any(name.startswith(b) for b in banned):
            found.append(f"pyproject.toml depends on {requirement}")
    return found
