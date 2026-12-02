"""Draw the diagrams of the README as SVG.

    python bench/diagrams.py     writes docs/assets/how-it-works.svg, request-path.svg and tiers.svg

The look is the one of chart.py. The only measured figures in a diagram are
the CPU times of request-path.svg, and they come from bench/results/latest.json.

A README shows a diagram at about two thirds of its size, so no text here is
smaller than 17. Line breaks are set by hand, because SVG does not wrap text.
The fonts of a reader differ, so each line leaves room to spare.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from xml.sax.saxutils import escape

from chart import ASSETS, GREEN, GREY, INK, MARGIN, MUTED, ORANGE, RESULTS, ROOT, RULE, WIDTH, sheet, text

MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace"
WHITE = "#FFFFFF"
GREY_TINT = "#ECEEE9"
GREEN_TINT = "#DDEBE4"
ORANGE_TINT = "#FDE7D9"
# An orange that is dark enough for a heading on the orange tint.
ORANGE_INK = "#A63C00"
INNER = WIDTH - 2 * MARGIN

ARROW_HEAD = (
    '<defs><marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
    f'orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="{MUTED}"/></marker></defs>'
)

# ---------------------------------------------------------------------------
# Shapes


def box(
    x: float,
    y: float,
    width: float,
    height: float,
    *,
    fill: str = WHITE,
    stroke: str = RULE,
    dashed: bool = False,
) -> str:
    dash = ' stroke-dasharray="7 6"' if dashed else ""
    return (
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" rx="12" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="2"{dash}/>'
    )


def lines(
    x: float,
    y: float,
    rows: Sequence[str],
    *,
    size: int,
    weight: int = 400,
    fill: str = INK,
    anchor: str = "start",
    pitch: float | None = None,
) -> list[str]:
    """Return one text element for each row, from the baseline ``y`` downwards."""
    step = pitch if pitch is not None else size * 1.4
    return [
        text(x, y + index * step, row, size=size, weight=weight, fill=fill, anchor=anchor)
        for index, row in enumerate(rows)
    ]


def code(x: float, y: float, content: str, *, weight: int = 400, fill: str = INK) -> str:
    """Return a line in the fixed-width font."""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{MONO}" font-size="18" font-weight="{weight}" '
        f'fill="{fill}">{escape(content)}</text>'
    )


def arrow(x1: float, y1: float, x2: float, y2: float) -> str:
    return (
        f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{MUTED}" stroke-width="2.5" '
        'marker-end="url(#head)"/>'
    )


def titled(
    x: float, y: float, title: str, note: str, *, colour: str = MUTED, size: int = 17, spaced: bool = True
) -> str:
    """Return a bold title with a note in plain text after it, as one line that flows."""
    spacing = ' letter-spacing="1.5"' if spaced else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="700" fill="{colour}"{spacing}>'
        f"{escape(title)}"
        f'<tspan dx="14" font-size="18" font-weight="400" fill="{MUTED}" letter-spacing="0">{escape(note)}</tspan>'
        "</text>"
    )


def step_row(
    y: float, height: float, steps: Sequence[tuple[str, Sequence[str]]], *, numbered: bool
) -> list[str]:
    """Return a row of boxes, one for each step, with an arrow between neighbours."""
    gap = 36
    width = (INNER - gap * (len(steps) - 1)) / len(steps)
    parts: list[str] = []
    for index, (title, body) in enumerate(steps):
        x = MARGIN + index * (width + gap)
        parts.append(box(x, y, width, height))
        title_y = y + 46
        if numbered:
            parts += [
                f'<circle cx="{x + 39:.1f}" cy="{y + 40:.1f}" r="17" fill="{GREEN}"/>',
                text(x + 39, y + 47, str(index + 1), size=19, weight=700, fill=WHITE, anchor="middle"),
            ]
            title_y = y + 94
        parts.append(text(x + 22, title_y, title, size=21, weight=700))
        parts += lines(x + 22, title_y + 33, body, size=18, fill=MUTED, pitch=25)
        if index:
            parts.append(arrow(x - gap + 6, y + height / 2, x - 6, y + height / 2))
    return parts


# ---------------------------------------------------------------------------
# How it works

STARTUP_STEPS = (
    ("Check the code", ("It may only build", "a QuerySet from", "its parameters.")),
    ("Run it twice", ("With two samples", "for each parameter.", "Django writes SQL.")),
    ("Compare the SQL", ("Same text, and a", "placeholder that", "follows the value.")),
    ("Keep the plan", ("One statement for", "each range where", "the SQL differs.")),
)
REQUEST_STEPS = (
    ("Pick the case", ("5 is inside the", "column's range.")),
    ("Bind the value", ("The placeholder", "gets 5.")),
    ("Run the SQL", ("In Python, or", "from Rust.")),
    ("Write the JSON", ("The same bytes", "as before.")),
)
# The route of the README, and what its first two runs look like. The SQL is
# shortened: Django writes the table name before each column.
EXAMPLE_ROUTE = 'Article.objects.filter(published=True, score__gte=min_score).order_by("id")'
EXAMPLE_SQL = "… WHERE (published AND score >= %s)"
EXAMPLE_RUNS = (
    ("run 1", "min_score = 1", "%s = 1", MUTED, 400),
    ("run 2", "min_score = 32766", "%s = 32766", MUTED, 400),
    ("plan", "kept for requests", "%s = min_score", GREEN, 700),
)
EXAMPLE_COLUMNS = (24, 104, 312, 724)


def how_it_works() -> str:
    """Return the diagram of the two phases: the capture at startup, and one request."""
    height = 1090
    parts = sheet(
        "How quickset works: it captures the SQL once, then serves each request from it",
        "how it works",
        "Capture once, serve many times",
        "Django still writes the SQL. quickset compares what it wrote, and keeps it.",
        height=height,
    )
    parts.append(ARROW_HEAD)

    parts.append(titled(MARGIN, 292, "WHEN THE SERVER STARTS", "once for each route"))
    parts += step_row(312, 200, STARTUP_STEPS, numbered=True)

    panel_y = 548
    parts += [
        box(MARGIN, panel_y, INNER, 204),
        code(MARGIN + 24, panel_y + 44, EXAMPLE_ROUTE),
        f'<line x1="{MARGIN + 24}" y1="{panel_y + 66}" x2="{WIDTH - MARGIN - 24}" y2="{panel_y + 66}" '
        f'stroke="{RULE}" stroke-width="2"/>',
    ]
    for row, (label, values, bound, colour, weight) in enumerate(EXAMPLE_RUNS):
        y = panel_y + 104 + row * 36
        for offset, cell in zip(EXAMPLE_COLUMNS, (label, values, EXAMPLE_SQL, bound), strict=True):
            parts.append(code(MARGIN + offset, y, cell, weight=weight, fill=colour))

    note_y = 780
    parts += [
        box(MARGIN, note_y, INNER, 62, fill="none", stroke=GREY, dashed=True),
        text(
            WIDTH / 2,
            note_y + 38,
            "Not provable? The route stays an ordinary Django-Bolt route, and quickset check says why.",
            size=18,
            fill=MUTED,
            anchor="middle",
        ),
    ]

    parts.append(titled(MARGIN, 890, "FOR EACH REQUEST", "for example GET /articles?min_score=5"))
    parts += step_row(910, 130, REQUEST_STEPS, numbered=False)
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------------------
# The path of one request

COLUMN_WIDTH = 152
COLUMN_GAP = 10
BLOCK_HEIGHT = 96
# The centre of each column of figures, to the right of the lanes.
THREADS_X, LOOP_X = 958, 1072

GREY_BLOCK = {"fill": GREY_TINT, "stroke": GREY_TINT}
DATABASE_BLOCK = {"fill": WHITE, "stroke": GREY}
GREEN_BLOCK = {"fill": GREEN_TINT, "stroke": GREEN}
ORANGE_BLOCK = {"fill": ORANGE_TINT, "stroke": ORANGE}

READ = (("Read the", "request"), "Bolt, Rust", GREY_BLOCK)
QUERY = (("Run the", "query"), "PostgreSQL", DATABASE_BLOCK)
ENCODE = (("Check rows,", "write JSON"), "Bolt, msgspec", GREY_BLOCK)

# Each lane: its title, a note, the colour of the title, and its blocks as
# (first column, columns spanned, rows of the label, who does it, colours).
LANES = (
    (
        "Django-Bolt",
        "every request repeats all five steps",
        INK,
        (
            (0, 1, *READ),
            (1, 1, ("Build the", "QuerySet"), "your code", GREY_BLOCK),
            (2, 1, ("Compile it", "to SQL"), "Django", GREY_BLOCK),
            (3, 1, *QUERY),
            (4, 1, *ENCODE),
        ),
    ),
    (
        "quickset, plan tier",
        "your function is not called, Django compiles nothing",
        GREEN,
        (
            (0, 1, *READ),
            (1, 2, ("Pick the statement,", "bind the values"), "quickset", GREEN_BLOCK),
            (3, 1, *QUERY),
            (4, 1, *ENCODE),
        ),
    ),
    (
        "quickset, native tier",
        "no Python runs for the request",
        ORANGE_INK,
        (
            (
                0,
                3,
                ("Read the request, pick the", "statement, bind the values"),
                "quickset, in Rust",
                ORANGE_BLOCK,
            ),
            (3, 1, *QUERY),
            (4, 1, ("Write the", "JSON"), "in Rust", ORANGE_BLOCK),
        ),
    ),
)


def block(
    first: int, span: int, rows: Sequence[str], who: str, colours: dict[str, str], y: float
) -> list[str]:
    """Return one step of a lane: a box over ``span`` columns, with what happens and who does it."""
    x = MARGIN + first * (COLUMN_WIDTH + COLUMN_GAP)
    width = span * COLUMN_WIDTH + (span - 1) * COLUMN_GAP
    return [
        box(x, y, width, BLOCK_HEIGHT, **colours),
        *lines(x + 14, y + 30, rows, size=18, weight=700, pitch=23),
        text(x + 14, y + 82, who, size=17, fill=MUTED),
    ]


def request_path(results: dict) -> str:
    """Return the diagram of what runs for one request on each tier, with the measured CPU time."""
    cpu = {m["variant"]: m["cpu_us_per_request"] for m in results["measurements"] if m["workload"] == "list"}
    figures = (
        ((THREADS_X, "bolt"), (LOOP_X, "bolt-loop")),
        ((THREADS_X, "plan"), (LOOP_X, "plan-loop")),
        (((THREADS_X + LOOP_X) / 2, "native"),),
    )
    figure_colours = (INK, GREEN, ORANGE)
    parts = sheet(
        "What runs for one request on each tier, and the CPU time it takes",
        "one request",
        "What runs for one request",
        "A read route that returns 10 rows. Each lane is one request, left to right.",
        height=900,
    )
    middle = (THREADS_X + LOOP_X) / 2
    parts += [
        text(middle, 282, "CPU for one request", size=17, weight=700, fill=MUTED, anchor="middle"),
        text(THREADS_X, 310, "threads", size=17, fill=MUTED, anchor="middle"),
        text(LOOP_X, 310, "event loop", size=17, fill=MUTED, anchor="middle"),
    ]
    for index, (title, note, colour, blocks) in enumerate(LANES):
        y = 310 + index * 172
        parts.append(titled(MARGIN, y, title, note, colour=colour, size=22, spaced=False))
        for first, span, rows, who, colours in blocks:
            parts += block(first, span, rows, who, colours, y + 22)
        for x, variant in figures[index]:
            parts.append(
                text(
                    x,
                    y + 22 + BLOCK_HEIGHT / 2 + 10,
                    f"{cpu[variant]:,.0f} µs",
                    size=26,
                    weight=700,
                    fill=figure_colours[index],
                    anchor="middle",
                )
            )
    parts += [
        text(
            MARGIN,
            826,
            "Event-loop reads (BOLT_ASYNC_ORM_ON_LOOP) and the native tier need Django-Bolt's master branch.",
            size=18,
            fill=MUTED,
        ),
        text(
            MARGIN,
            852,
            f"The server's CPU, measured {results['conditions']['date'][:10]} with one process: docs/BENCHMARKS.md.",
            size=18,
            fill=MUTED,
        ),
        "</svg>",
    ]
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------------------
# Which tier serves a route

QUESTION_WIDTH = 600
QUESTION_HEIGHT = 108
QUESTION_PITCH = 144
FIRST_QUESTION_Y = 330
# Where the arrows between the questions run.
SPINE_X = MARGIN + 60
OUTCOME_X = MARGIN + 700

# Each question, what it means in practice, and the label of the arrow for "yes".
QUESTIONS = (
    (
        ("Does the function only build a QuerySet", "from its parameters?"),
        "No clock, no request state, no custom manager.",
        "yes",
    ),
    (
        ("Does Django write the same SQL for", "every value in a range?"),
        "Not yet: icontains, a parameter in a slice, __date.",
        "yes: the plan tier is open",
    ),
    (
        ("Did you ask for the native tier?",),
        'With tier="native" on the Quickset or on one route.',
        "yes",
    ),
    (
        ("Is the route public, on PostgreSQL, with", "column types the executor writes?"),
        "No auth. int, text, bool, date, datetime, uuid columns.",
        "yes",
    ),
)


def outcome(y: float, title: str, colour: str, rows: Sequence[str], colours: dict[str, str]) -> list[str]:
    """Return the box of a tier, to the right of the two questions that lead to it."""
    height = QUESTION_PITCH + QUESTION_HEIGHT
    # The title and the rows, as one block in the middle of the box.
    title_y = y + (height - 40 - 26 * len(rows)) / 2 + 26
    return [
        box(OUTCOME_X, y, INNER - 700, height, **colours),
        text(OUTCOME_X + 24, title_y, title, size=26, weight=700, fill=colour),
        *lines(OUTCOME_X + 24, title_y + 40, rows, size=18, pitch=26),
    ]


def tiers() -> str:
    """Return the diagram of the checks that decide the tier of a route."""
    parts = sheet(
        "Which tier serves a route: the checks, in order",
        "tiers",
        "Which tier serves a route?",
        "A route moves up only when a check passes. quickset check prints each no.",
        height=1060,
    )
    parts += [
        ARROW_HEAD,
        code(MARGIN, 292, '@quickset.get("/articles")'),
        arrow(SPINE_X, 304, SPINE_X, FIRST_QUESTION_Y - 5),
    ]
    for index, (rows, meaning, yes) in enumerate(QUESTIONS):
        y = FIRST_QUESTION_Y + index * QUESTION_PITCH
        first_line = y + (QUESTION_HEIGHT - 27 * len(rows) - 28) / 2 + 22
        parts += [
            box(MARGIN, y, QUESTION_WIDTH, QUESTION_HEIGHT),
            *lines(MARGIN + 24, first_line, rows, size=21, weight=700, pitch=27),
            text(MARGIN + 24, first_line + 27 * (len(rows) - 1) + 29, meaning, size=17, fill=MUTED),
            # No: across, to the tier the route stays on.
            arrow(
                MARGIN + QUESTION_WIDTH + 6, y + QUESTION_HEIGHT / 2, OUTCOME_X - 6, y + QUESTION_HEIGHT / 2
            ),
            text(
                MARGIN + QUESTION_WIDTH + 50,
                y + QUESTION_HEIGHT / 2 - 10,
                "no",
                size=17,
                weight=700,
                fill=MUTED,
                anchor="middle",
            ),
            # Yes: down, to the next check.
            arrow(SPINE_X, y + QUESTION_HEIGHT + 5, SPINE_X, y + QUESTION_PITCH - 5),
            text(
                SPINE_X + 16,
                y + QUESTION_HEIGHT + 24,
                yes,
                size=17,
                weight=700,
                fill=GREEN if len(yes) > 3 else MUTED,
            ),
        ]
    parts += outcome(
        FIRST_QUESTION_Y,
        "orm tier",
        INK,
        ("Stays an ordinary", "Django-Bolt route.", "Nothing about it changes.", "quickset check says why."),
        GREY_BLOCK,
    )
    parts += outcome(
        FIRST_QUESTION_Y + 2 * QUESTION_PITCH,
        "plan tier",
        GREEN,
        (
            "Served from the recorded",
            "SQL, in Python.",
            "Auth, guards, logs and",
            "OpenAPI stay as they are.",
        ),
        GREEN_BLOCK,
    )
    native_y = FIRST_QUESTION_Y + 4 * QUESTION_PITCH
    parts += [
        box(MARGIN, native_y, QUESTION_WIDTH, 100, **ORANGE_BLOCK),
        text(MARGIN + 24, native_y + 44, "native tier", size=26, weight=700, fill=ORANGE_INK),
        text(MARGIN + 24, native_y + 78, "Served from Rust. No Python runs for the request.", size=18),
        *lines(
            OUTCOME_X + 24,
            native_y + 44,
            ("The default ceiling is plan.", "native is opt-in."),
            size=18,
            fill=MUTED,
            pitch=26,
        ),
        "</svg>",
    ]
    return "\n".join(parts) + "\n"


def main() -> None:
    results = json.loads(RESULTS.read_text())
    ASSETS.mkdir(parents=True, exist_ok=True)
    drawings = {
        "how-it-works.svg": how_it_works(),
        "request-path.svg": request_path(results),
        "tiers.svg": tiers(),
    }
    for name, drawing in drawings.items():
        (ASSETS / name).write_text(drawing)
        print(f"wrote {(ASSETS / name).relative_to(ROOT)}")


if __name__ == "__main__":
    main()
