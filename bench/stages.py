"""Where the time of one 10-row read goes, stage by stage, on PostgreSQL.

    make bench-stages

A reader asked which stage the plan tier saves: building the QuerySet,
compiling it to SQL, the database, or turning the rows into JSON. This script
times each stage on its own, in one process, with no HTTP and no server, on
the benchmark's database. It does what Django-Bolt and the plan tier do for
the 10-row route of bench/api.py:

    Django-Bolt   build the QuerySet -> compile it -> run it and fetch the rows
                  -> rows to dicts -> validate (msgspec.convert) -> encode JSON
    plan tier     bind the value -> run it and fetch the rows
                  -> rows to dicts -> validate -> encode JSON

Each stage runs ``--iterations`` times in a round. The rounds alternate the
order of the two paths, after a warm-up of both, so that neither one gets the
warmer caches. The report gives the median of the rounds, with the lowest and
the highest round. Both paths are also timed end to end, the same way, to
check that the stages add up.

The figures are the time of this one Python process, on one laptop. They show
which stage is large, not what a server answers. bench/run.py measures that.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "bench.settings")

MIN_SCORE = 10


async def list_articles(min_score: int = 0) -> list[Any]:
    """The function of the 10-row route, as bench/api.py declares it."""
    from tests.project.models import Article

    return Article.objects.filter(published=True, score__gte=min_score).order_by("id")[:10]


def timed(work: Callable[[], Any], iterations: int) -> float:
    """Run ``work`` ``iterations`` times and return the microseconds of one run."""
    start = time.perf_counter_ns()
    for _ in range(iterations):
        work()
    return (time.perf_counter_ns() - start) / iterations / 1000


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--iterations", type=int, default=2000, help="runs of each stage in a round")
    parser.add_argument("--rounds", type=int, default=9, help="rounds; the median is reported")
    parser.add_argument("--output", default="stages", help="the name of the result files in bench/results")
    parser.add_argument("--server-cpus", default="0", help="the CPUs of this process; empty to pin nothing")
    parser.add_argument("--load-cpus", default="", help="unused: there is no load generator here")
    args = parser.parse_args()
    if args.server_cpus:
        os.sched_setaffinity(0, {int(cpu) for cpu in args.server_cpus.split(",")})

    from bench import run

    run.prepare_database()

    import django
    import msgspec
    from django.db import connection

    from quickset.capture import capture
    from quickset.params import read_params
    from quickset.shape import read_shape
    from tests.project.models import Article
    from tests.routes import ArticleOut

    fields = ArticleOut.__struct_fields__
    response = list[ArticleOut]
    encoder = msgspec.json.Encoder()

    # -- Django-Bolt: what it does with the QuerySet that the handler returns.
    def build() -> Any:
        return (
            Article.objects.filter(published=True, score__gte=MIN_SCORE).order_by("id")[:10].values(*fields)
        )

    compiler = build().query.get_compiler(using="default")
    sql, params = compiler.as_sql()
    converters = compiler.get_converters([column for column, _, _ in compiler.select[: compiler.col_count]])
    names = list(fields)
    indexes = range(len(names))

    def fetch(statement: str, values: Any) -> list[tuple[Any, ...]]:
        with connection.cursor() as cursor:
            cursor.execute(statement, values)
            return cursor.fetchall()

    rows = fetch(sql, params)

    def to_dicts_as_django() -> list[dict[str, Any]]:
        source = compiler.apply_converters(rows, converters) if converters else rows
        return [{names[index]: row[index] for index in indexes} for row in source]

    dicts = to_dicts_as_django()
    validated = msgspec.convert(dicts, response)

    # -- The plan tier: the statement that quickset recorded, bound for this request.
    plan = capture(list_articles, read_params(list_articles, "/list"), read_shape(response), max_cases=64)
    statement = plan.statement_for({"min_score": MIN_SCORE})
    assert statement is not None and statement.sql == sql, "the plan must hold the SQL that Django compiles"
    bound = statement.bind({"min_score": MIN_SCORE})
    assert list(bound) == list(params), "the plan must bind what Django binds"

    def to_dicts_as_plan() -> list[dict[str, Any]]:
        return [dict(zip(names, row, strict=True)) for row in rows]

    assert to_dicts_as_plan() == dicts, "both paths must give the same rows"

    def orm_end_to_end() -> bytes:
        return encoder.encode(msgspec.convert(list(build()), response))

    def plan_end_to_end() -> bytes:
        found = fetch(statement.sql, statement.bind({"min_score": MIN_SCORE}))
        return encoder.encode(
            msgspec.convert([dict(zip(names, row, strict=True)) for row in found], response)
        )

    assert orm_end_to_end() == plan_end_to_end(), "both paths must give the same bytes"

    stages: dict[str, dict[str, Callable[[], Any]]] = {
        "django-bolt": {
            "build the QuerySet": build,
            "compile it to SQL": lambda: build().query.get_compiler(using="default").as_sql(),
            "run it and fetch the rows": lambda: fetch(sql, params),
            "rows to dicts": to_dicts_as_django,
            "validate (msgspec.convert)": lambda: msgspec.convert(dicts, response),
            "encode JSON": lambda: encoder.encode(validated),
            "end to end": orm_end_to_end,
        },
        "plan tier": {
            "bind the value": lambda: statement.bind({"min_score": MIN_SCORE}),
            "run it and fetch the rows": lambda: fetch(
                statement.sql, statement.bind({"min_score": MIN_SCORE})
            ),
            "rows to dicts": to_dicts_as_plan,
            "validate (msgspec.convert)": lambda: msgspec.convert(dicts, response),
            "encode JSON": lambda: encoder.encode(validated),
            "end to end": plan_end_to_end,
        },
    }
    # "compile it to SQL" times a build too. Its own share is that minus a build.
    compile_includes_build = True

    # Warm both paths, then alternate their order from round to round.
    for path in stages.values():
        for work in path.values():
            timed(work, max(args.iterations // 10, 50))
    samples: dict[str, dict[str, list[float]]] = {
        path: {stage: [] for stage in works} for path, works in stages.items()
    }
    order = list(stages)
    for round_number in range(args.rounds):
        for path in order if round_number % 2 == 0 else list(reversed(order)):
            for stage, work in stages[path].items():
                samples[path][stage].append(timed(work, args.iterations))

    results: dict[str, list[dict[str, Any]]] = {}
    for path, by_stage in samples.items():
        rows_out = []
        for stage, values in by_stage.items():
            median = statistics.median(values)
            if stage == "compile it to SQL" and compile_includes_build:
                build_median = statistics.median(by_stage["build the QuerySet"])
                median -= build_median
                low, high = min(values) - build_median, max(values) - build_median
            else:
                low, high = min(values), max(values)
            rows_out.append(
                {"stage": stage, "us": round(median, 2), "low_us": round(low, 2), "high_us": round(high, 2)}
            )
        results[path] = rows_out

    facts = {
        "date": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "machine": f"{platform.machine()}, {os.cpu_count()} CPUs visible, {platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "django": django.get_version(),
        "msgspec": msgspec.__version__,
        "database": f"PostgreSQL in a second container, {run.ARTICLES} articles, the 10-row query of the benchmark",
        "method": (
            f"one process, no HTTP; each stage {args.iterations} times a round, {args.rounds} rounds, "
            "the order of the two paths alternating; the median round, and the lowest and highest"
        ),
        "converters": "none" if not converters else ", ".join(sorted({type(c).__name__ for c in converters})),
    }
    document = {"conditions": facts, "results": results}
    out = ROOT / "bench" / "results"
    out.mkdir(exist_ok=True)
    (out / f"{args.output}.json").write_text(json.dumps(document, indent=2) + "\n")
    report = markdown(document)
    (out / f"{args.output}.md").write_text(report)
    print(report)


ORDER = (
    "build the QuerySet",
    "compile it to SQL",
    "bind the value",
    "run it and fetch the rows",
    "rows to dicts",
    "validate (msgspec.convert)",
    "encode JSON",
)


def markdown(document: dict[str, Any]) -> str:
    by_path = {path: {row["stage"]: row for row in rows} for path, rows in document["results"].items()}
    bolt, plan = by_path["django-bolt"], by_path["plan tier"]
    lines = ["# Stages of one 10-row read", "", "Written by `bench/stages.py`. Do not edit by hand.", ""]
    lines += ["| Condition | Value |", "| --- | --- |"]
    lines += [f"| {name} | {value} |" for name, value in document["conditions"].items()]
    lines += ["", "Microseconds for one read: the median round, then the lowest and the highest round.", ""]
    lines += ["| Stage | Django-Bolt | Plan tier |", "| --- | ---: | ---: |"]
    for stage in ORDER:
        lines.append(f"| {stage} | {cell(bolt.get(stage))} | {cell(plan.get(stage))} |")
    sums = [sum(path[stage]["us"] for stage in ORDER if stage in path) for path in (bolt, plan)]
    lines.append(f"| **sum of the stages** | **{sums[0]:,.1f}** | **{sums[1]:,.1f}** |")
    lines.append(f"| end to end, timed as one | {cell(bolt['end to end'])} | {cell(plan['end to end'])} |")
    return "\n".join(lines) + "\n"


def cell(row: dict[str, Any] | None) -> str:
    if row is None:
        return "—"
    return f"{row['us']:,.1f} ({row['low_us']:,.1f} to {row['high_us']:,.1f})"


if __name__ == "__main__":
    main()
