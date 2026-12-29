"""Turns operation counts into dollars. Pricing happens after the run (D-007)."""

from collections.abc import Mapping

from percolate import ledger
from percolate.config import Prices

# Counted and shown, but not charged to either path: call counts (tokens carry the price),
# one-off monitor setup, and upkeep of a document index that a search engine already has.
NOT_CHARGED = {ledger.JUDGE_CALL, ledger.EMBED_MONITOR, ledger.INDEX_PASSAGE}


def cost_by_operation(ops: Mapping[str, float], prices: Prices) -> dict[str, float]:
    """Dollars per operation. An operation without a price is an error, never free."""
    unit = {
        ledger.SEARCH: prices.search,
        ledger.EMBED_PASSAGE: prices.embed_passage,
        ledger.ANN_COMPARISON: prices.ann_per_million_vectors / 1e6,
        ledger.CE_PAIR: prices.ce_pair,
    }
    for model, price in prices.judge_per_mtok.items():
        unit[ledger.JUDGE_IN + model] = price.input / 1e6
        unit[ledger.JUDGE_OUT + model] = price.output / 1e6
    return {op: count * unit[op] for op, count in ops.items() if op not in NOT_CHARGED}


def total_cost(ops: Mapping[str, float], prices: Prices) -> float:
    return sum(cost_by_operation(ops, prices).values())


def index_upkeep(ops: Mapping[str, float], prices: Prices) -> float:
    """What pull would also pay if it embedded its document index itself (D-026)."""
    return ops.get(ledger.INDEX_PASSAGE, 0) * prices.embed_passage


def at_change_rate(ops: Mapping[str, float], factor: float) -> dict[str, float]:
    """The operations if `factor` times as many changes arrived (D-030). All work follows the
    changes except scheduled searches. It assumes the same mix of news, and that a
    search returns `factor` times as many pages at the same price, so that pull reads them all."""
    return {op: count if op == ledger.SEARCH else count * factor for op, count in ops.items()}


def break_even_search_price(
    push: Mapping[str, float], pull: Mapping[str, float], prices: Prices
) -> float | None:
    """The search price at which both paths cost the same. Push is cheaper above it.

    Zero or less means push is cheaper at any search price. None if pull ran no search.
    """
    searches = pull.get(ledger.SEARCH, 0)
    if not searches:
        return None
    other = {op: n for op, n in pull.items() if op != ledger.SEARCH}
    return (total_cost(push, prices) - total_cost(other, prices)) / searches
