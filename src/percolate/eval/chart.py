"""What the charts share: colours, fonts and how a dollar amount is written."""

import math
import textwrap
from typing import Any

SURFACE, INK, MUTED, GRID = "#ffffff", "#191919", "#666666", "#e4e4e4"
DASHES = (0, (4, 2.7))  # of a reference line


def pyplot() -> Any:
    """Imported late, because only the charts need it."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"],
            "font.size": 10,
            "text.color": INK,
            "axes.edgecolor": GRID,
            "axes.labelcolor": MUTED,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "axes.facecolor": SURFACE,
            "figure.facecolor": SURFACE,
            "figure.constrained_layout.h_pad": 0.12,
            "figure.constrained_layout.w_pad": 0.12,
        }
    )
    return plt


def frame(figure: Any, title: str, caption: str) -> None:
    """An image travels without its page, so it carries its own scope."""
    figure.suptitle(
        title,
        **{"x": 0.012, "ha": "left", "fontsize": 14, "fontweight": "semibold", "color": INK},
    )
    figure.supxlabel(
        "\n".join(textwrap.wrap(caption.replace("`", ""), 165)),
        **{"x": 0.012, "ha": "left", "fontsize": 8.5, "color": MUTED},
    )


def clean(axis: Any, title: str, grid: str) -> None:
    axis.set_title(title, loc="left", fontsize=11, fontweight="semibold", color=INK, pad=10)
    axis.grid(True, axis=grid, color=GRID, linewidth=0.8)
    axis.set_axisbelow(True)
    axis.tick_params(length=0, which="both")
    for side in ("top", "right", "left"):
        axis.spines[side].set_visible(False)


def dollars(value: float) -> str:
    """Without an exponent, which `g` uses for small numbers."""
    if value >= 1:
        return f"${value:,.2f}".removesuffix(".00")
    if value >= 0.1:
        return f"${value:.2f}"
    digits = 1 - math.floor(math.log10(value))  # two significant ones
    return "$" + f"{value:.{digits}f}".rstrip("0")
