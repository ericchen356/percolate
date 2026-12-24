"""Generate the Percolate system-design diagram (SVG + PNG)."""
import subprocess
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs"
W, H = 2200, 1110

C = {
    "agent": "#F3F0FA",
    "gray": "#F7F7F5",
    "group": "#F6F9FD",
    "inner": "#E6F0FA",
    "serve": "#FCF1C0",
    "stroke": "#2B2B2B",
    "lane": "#8A8A8A",
    "label": "#6B6B6B",
    "sub": "#444444",
}

parts = []


def box(x1, y1, x2, y2, title, sub=None, fill=C["gray"], dashed=False):
    dash = ' stroke-dasharray="9 7"' if dashed else ""
    parts.append(
        f'<rect x="{x1}" y="{y1}" width="{x2 - x1}" height="{y2 - y1}" rx="14" '
        f'fill="{fill}" stroke="{C["stroke"]}" stroke-width="2"{dash}/>'
    )
    cx = (x1 + x2) / 2
    if sub:
        cy = (y1 + y2) / 2
        parts.append(text(cx, cy - 6, title, 30, "600", "#111", "middle"))
        parts.append(text(cx, cy + 34, sub, 23, "400", C["sub"], "middle"))
    else:
        parts.append(text(cx, (y1 + y2) / 2 + 10, title, 30, "600", "#111", "middle"))


def text(x, y, s, size, weight, color, anchor="start"):
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (
        f'<text x="{x}" y="{y}" font-family="Inter" font-size="{size}" font-weight="{weight}" '
        f'fill="{color}" text-anchor="{anchor}">{s}</text>'
    )


def arrow(points):
    d = "M " + " L ".join(f"{x} {y}" for x, y in points)
    parts.append(
        f'<path d="{d}" fill="none" stroke="{C["stroke"]}" stroke-width="2" marker-end="url(#ah)"/>'
    )


def lane(y, name):
    parts.append(text(40, y + 10, name, 30, "400", C["lane"]))


def label(x, y, s):
    parts.append(text(x, y, s, 23, "400", C["label"]))


# ---- lanes -------------------------------------------------------------
lane(120, "stream")
lane(340, "match")
lane(640, "judge")
lane(960, "deliver")

# ---- stream row ----------------------------------------------------------
box(220, 60, 620, 180, "crawler", "new + edited pages", fill=C["agent"])
box(680, 60, 1120, 180, "diff", "new text only · version hash")
arrow([(620, 120), (676, 120)])
box(1600, 60, 2020, 180, "monitor's agent", "acts on the alert", fill=C["agent"])

# diff -> embed
arrow([(900, 180), (900, 230), (420, 230), (420, 276)])
label(445, 218, "one event per change, as crawled")

# ---- match row -----------------------------------------------------------
box(220, 280, 620, 400, "embed", "once per page, not per monitor")
box(680, 280, 1140, 400, "monitor index", "page → nearest standing queries")
box(1200, 280, 1560, 400, "cascade", "cross-encoder · calibrated cut")
box(1620, 280, 2020, 400, "router", "push or pull, per monitor")
arrow([(620, 340), (676, 340)])
arrow([(1140, 340), (1196, 340)])
arrow([(1560, 340), (1616, 340)])

# router -> judge group
arrow([(1820, 400), (1820, 466)])

# ---- judge group ---------------------------------------------------------
parts.append(
    f'<rect x="220" y="470" width="1800" height="340" rx="16" fill="{C["group"]}" '
    f'stroke="{C["stroke"]}" stroke-width="2" stroke-dasharray="9 7"/>'
)
label(250, 508, "judge · once per story, fanned out to every matching monitor")
parts.append(text(256, 588, "push", 26, "400", C["lane"]))
parts.append(text(256, 744, "pull", 26, "400", C["lane"]))

box(400, 530, 720, 642, "story cluster", "MinHash + embeddings", fill=C["inner"], dashed=True)
box(770, 530, 1110, 642, "monitor state", "already sent? per monitor", fill=C["inner"], dashed=True)
box(1160, 530, 1520, 642, "LLM judge", "relevant · legit · new · recent", fill=C["inner"], dashed=True)
box(1570, 530, 1870, 642, "fan out", "one verdict → N monitors", fill=C["inner"], dashed=True)
arrow([(720, 586), (766, 586)])
arrow([(1110, 586), (1156, 586)])
arrow([(1520, 586), (1566, 586)])

box(400, 686, 1120, 798, "scheduled search (fallback)", "aggregate monitors · same judge", fill=C["inner"], dashed=True)

# group -> alert
arrow([(540, 810), (540, 896)])
label(570, 862, "alert + ledger (cost · latency · recall)")

# ---- deliver row ---------------------------------------------------------
box(220, 900, 860, 1020, "alert", "story · sources · confidence", fill=C["serve"])
box(920, 900, 1520, 1020, "webhook", "only on real change, ~1 min after crawl", fill=C["serve"])
arrow([(860, 960), (916, 960)])

# webhook -> agent (loop on the right)
arrow([(1220, 900), (1220, 856), (2120, 856), (2120, 120), (2024, 120)])

svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
    '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" '
    f'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="{C["stroke"]}"/></marker></defs>'
    f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>'
    + "".join(parts)
    + "</svg>"
)

svg_path = OUT / "percolate-architecture.svg"
png_path = OUT / "percolate-architecture.png"
svg_path.write_text(svg, encoding="utf-8")
subprocess.run(["rsvg-convert", "-o", str(png_path), str(svg_path)], check=True)
print(svg_path, png_path)
