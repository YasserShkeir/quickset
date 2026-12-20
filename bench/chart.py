"""Draw the benchmark results as SVG charts.

    python bench/chart.py            reads bench/results/latest.json, writes docs/assets/benchmark-*.svg

Every number in a chart comes from the results file. Nothing is typed by hand.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "bench" / "results" / "latest.json"
ASSETS = ROOT / "docs" / "assets"

WIDTH, HEIGHT = 1200, 760
MARGIN = 72
LABEL_WIDTH = 400
BAR_HEIGHT = 48
BAR_GAP = 24
FIRST_BAR_Y = 268

INK = "#14201B"
MUTED = "#5C6B64"
RULE = "#E4E1D8"
PAPER = "#FBFAF6"
GREEN = "#0C4B33"
ORANGE = "#F25C05"
GREY = "#A9B2AD"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

# The mark of docs/assets/logo.svg, drawn in a 512 by 512 box.
LOGO = f"""
  <defs>
    <polygon id="bolt" points="60,0 10,90 45,90 30,160 90,60 55,60"
             transform="translate(186 330) rotate(-54) scale(1.72)" stroke-linejoin="round"/>
    <mask id="around-the-bolt">
      <rect width="512" height="512" fill="#fff"/>
      <use href="#bolt" fill="#000" stroke="#000" stroke-width="15"/>
    </mask>
  </defs>
  <g transform="translate({MARGIN - 6} {MARGIN - 14}) scale(0.125)">
    <circle cx="236" cy="236" r="150" fill="none" stroke="{GREEN}" stroke-width="58" mask="url(#around-the-bolt)"/>
    <use href="#bolt" fill="{ORANGE}"/>
  </g>"""

# The order and the colour of the bars. The two baselines are grey.
VARIANTS = (
    ("bolt", "Django-Bolt", GREY),
    ("bolt-loop", "Django-Bolt, reads on its loop", GREY),
    ("plan", "quickset, plan tier", GREEN),
    ("plan-loop", "quickset, plan tier, on the loop", GREEN),
    ("native", "quickset, native tier", ORANGE),
)

WORKLOAD_TITLES = {
    "list": "10 rows from PostgreSQL, filtered and ordered",
    "page": "100 rows from PostgreSQL",
    "detail": "1 row by primary key",
}


@dataclass(frozen=True)
class Metric:
    key: str
    file_name: str
    heading: str
    unit: str
    note: str


METRICS = (
    Metric("requests_per_second", "throughput", "Requests per second", "", "Higher is better."),
    Metric(
        "cpu_us_per_request",
        "cpu",
        "Server CPU for each request",
        " µs",
        "Lower is better. The database is not counted.",
    ),
)


def text(
    x: float, y: float, content: str, *, size: int, weight: int = 400, fill: str = INK, anchor: str = "start"
) -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
        f'text-anchor="{anchor}">{escape(content)}</text>'
    )


def rule(y: int) -> str:
    """Return a ruled line across the sheet."""
    return f'<line x1="{MARGIN}" y1="{y}" x2="{WIDTH - MARGIN}" y2="{y}" stroke="{RULE}" stroke-width="2"/>'


def sheet(title: str, label: str, heading: str, note: str, *, height: int = HEIGHT) -> list[str]:
    """Return the top of a figure: the paper, the mark and the name, a label, a heading and a note.

    The diagrams of bench/diagrams.py start with it too, so every figure of the
    README looks like one set.
    """
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" font-family="{FONT}" role="img">',
        f"<title>{escape(title)}</title>",
        f'<rect width="{WIDTH}" height="{height}" fill="{PAPER}"/>',
        LOGO,
        text(MARGIN + 66, MARGIN + 30, "quickset", size=34, weight=700),
        text(WIDTH - MARGIN, MARGIN + 28, label, size=22, fill=MUTED, anchor="end"),
        rule(MARGIN + 62),
        text(MARGIN, 190, heading, size=44, weight=700),
        text(MARGIN, 230, note, size=22, fill=MUTED),
    ]


# The results file of 2026-12-02 was written before it had `settings`. These were its values.
SETTINGS_BEFORE = {"seconds": 8, "runs": 5, "connections": 64, "pinned": True}


def how_it_ran(results: dict) -> tuple[str, str]:
    """Return the two lines under a chart: what ran, and how it was measured."""
    settings = {**SETTINGS_BEFORE, **results.get("settings", {})}
    # "aarch64, 11 CPUs visible, Linux 6.12" becomes "aarch64, 11 CPUs".
    machine = ", ".join(results["conditions"]["machine"].split(", ")[:2]).replace(" visible", "")
    not_pinned = "" if settings["pinned"] else " CPUs not pinned."
    return (
        "One server process. PostgreSQL 17 in a second container. The same bytes from every variant.",
        f"wrk with {settings['connections']} connections, median of {settings['runs']} runs of "
        f"{settings['seconds']} seconds. Docker, {machine}.{not_pinned}",
    )


def on_master(results: dict) -> bool:
    """Return whether the run was made on a build of Django-Bolt from source, and not on a release.

    Before release 0.14.0 that was its master branch, and the report said "(master)".
    """
    label = results["conditions"]["django-bolt"]
    return "(master)" in label or "(built from source)" in label


def chart(results: dict, workload: str, metric: Metric) -> str:
    """Return one chart: a bar for each variant, for one workload and one metric."""
    measured = {m["variant"]: m[metric.key] for m in results["measurements"] if m["workload"] == workload}
    conditions = results["conditions"]
    longest = max(measured.values())
    bar_space = WIDTH - 2 * MARGIN - LABEL_WIDTH - 170
    what_ran, how_measured = how_it_ran(results)

    parts = sheet(
        f"{metric.heading}: {WORKLOAD_TITLES[workload]}",
        f"benchmark · {conditions['date'][:10]}" + (" · Django-Bolt master" if on_master(results) else ""),
        metric.heading,
        f"{WORKLOAD_TITLES[workload]}. {metric.note}",
    )
    for row, (variant, label, colour) in enumerate(VARIANTS):
        value = measured[variant]
        y = FIRST_BAR_Y + row * (BAR_HEIGHT + BAR_GAP)
        width = max(6.0, bar_space * value / longest)
        bar_x = MARGIN + LABEL_WIDTH
        baseline = y + BAR_HEIGHT / 2 + 9
        parts += [
            text(MARGIN, baseline, label, size=24, weight=600 if colour != GREY else 400),
            f'<rect x="{bar_x}" y="{y}" width="{width:.1f}" height="{BAR_HEIGHT}" rx="6" fill="{colour}"/>',
            text(bar_x + width + 16, baseline + 1, f"{value:,.0f}{metric.unit}", size=28, weight=700),
        ]
    footer_y = HEIGHT - MARGIN + 8
    parts += [
        rule(footer_y - 62),
        text(MARGIN, footer_y - 26, what_ran, size=19, fill=MUTED),
        text(MARGIN, footer_y, how_measured, size=19, fill=MUTED),
        "</svg>",
    ]
    return "\n".join(parts) + "\n"


def card(results: dict) -> str:
    """Return the summary card: the mark, the name, and the headline figures of the 10-row route."""
    measured = {
        m["variant"]: m["requests_per_second"] for m in results["measurements"] if m["workload"] == "list"
    }
    figures = (
        ("bolt", "Django-Bolt", INK, 400),
        ("plan-loop", "quickset, Python tier", GREEN, 600),
        ("native", "quickset, Rust tier", ORANGE, 600),
    )
    column = (WIDTH - 2 * MARGIN) / len(figures)
    footer_y = HEIGHT - MARGIN + 8
    mark = LOGO.replace(
        f"translate({MARGIN - 6} {MARGIN - 14}) scale(0.125)",
        f"translate({MARGIN - 18} {MARGIN - 20}) scale(0.34)",
    )
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" font-family="{FONT}" role="img">',
        "<title>quickset: requests per second on a 10-row route</title>",
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{PAPER}"/>',
        mark,
        text(MARGIN + 176, MARGIN + 78, "quickset", size=84, weight=700),
        text(MARGIN + 180, MARGIN + 124, "Django read routes, served from recorded SQL", size=27, fill=MUTED),
        rule(300),
        text(
            MARGIN,
            356,
            "Requests per second: 10 rows from PostgreSQL, one server process",
            size=24,
            fill=MUTED,
        ),
    ]
    # Under each figure: what it needs, and a bar of its size next to the largest one.
    longest = max(measured[variant] for variant, _, _, _ in figures)
    needs_master = on_master(results)
    for position, (variant, label, colour, weight) in enumerate(figures):
        x = MARGIN + position * column
        bar = max(8.0, (column - 48) * measured[variant] / longest)
        ours = weight == 600
        parts += [
            text(x, 462, f"{measured[variant]:,.0f}", size=92, weight=700, fill=colour),
            text(x, 504, label, size=25, weight=weight, fill=INK if ours else MUTED),
            f'<rect x="{x:.1f}" y="562" width="{bar:.1f}" height="18" rx="5" fill="{colour if ours else GREY}"/>',
        ]
        if ours and needs_master:
            parts.append(text(x, 534, "on Django-Bolt's master branch", size=20, fill=MUTED))
    parts += [
        rule(footer_y - 62),
        text(
            MARGIN,
            footer_y - 26,
            f"Measured {results['conditions']['date'][:10]} in Docker on one machine. "
            "The same bytes from every variant.",
            size=19,
            fill=MUTED,
        ),
        text(
            MARGIN,
            footer_y,
            "The Python tier reads on Django-Bolt's event loop. "
            f"Django-Bolt alone with that setting: {measured['bolt-loop']:,.0f}.",
            size=19,
            fill=MUTED,
        ),
        "</svg>",
    ]
    return "\n".join(parts) + "\n"


def main() -> None:
    results = json.loads(RESULTS.read_text())
    ASSETS.mkdir(parents=True, exist_ok=True)
    (ASSETS / "card.svg").write_text(card(results))
    print("wrote docs/assets/card.svg")
    for workload in WORKLOAD_TITLES:
        for metric in METRICS:
            target = ASSETS / f"benchmark-{workload}-{metric.file_name}.svg"
            target.write_text(chart(results, workload, metric))
            print(f"wrote {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
