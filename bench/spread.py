"""How steady the CPU figure is, across fresh server processes.

    make bench-spread        (django-bolt from PyPI: plain Django-Bolt and the plan tier)

A reader asked whether the saving in CPU for a request holds across repeated
runs and fresh processes, and how wide the spread is. This starts a new
server process for each variant, ``--processes`` times, alternating which
variant goes first. In each process it measures the 10-row route as
bench/run.py does: a 2-second warm-up, then ``--runs`` runs of ``--seconds``.
The report keeps every run, and gives the spread across the processes and
across all the runs.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench import run

ROOT = Path(__file__).resolve().parent.parent
VARIANTS = ("bolt", "plan")


def samples_of(server: run.Server, url: str, args: argparse.Namespace) -> list[dict[str, float]]:
    run.wrk(url, args, seconds=2)  # warm up: connections, caches
    samples = []
    for _ in range(args.runs):
        cpu_before = server.cpu_seconds()
        rate, p50, p99, requests, bad, errors = run.wrk(url, args, args.seconds)
        cpu = server.cpu_seconds() - cpu_before
        samples.append(
            {
                "requests_per_second": rate,
                "cpu_us_per_request": cpu / requests * 1e6,
                "p50_ms": p50,
                "p99_ms": p99,
                "bad_responses": bad,
                "socket_errors": errors,
            }
        )
    return samples


def spread(values: list[float]) -> dict[str, float]:
    return {"lowest": min(values), "median": statistics.median(values), "highest": max(values)}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--processes", type=int, default=5, help="fresh server processes for each variant")
    parser.add_argument("--runs", type=int, default=5, help="runs in each process")
    parser.add_argument("--seconds", type=int, default=8)
    parser.add_argument("--connections", type=int, default=64)
    parser.add_argument("--threads", type=int, default=2, help="the threads of wrk")
    parser.add_argument("--server-cpus", default="0-3")
    parser.add_argument("--load-cpus", default="4-5")
    parser.add_argument("--output", default="spread")
    args = parser.parse_args()

    run.prepare_database()
    by_name = {variant.name: variant for variant in run.VARIANTS}
    workload = run.WORKLOADS[0]
    results = ROOT / "bench" / "results"
    results.mkdir(exist_ok=True)
    reference: dict[str, bytes] = {}
    processes: list[dict[str, Any]] = []
    for number in range(args.processes):
        order = VARIANTS if number % 2 == 0 else tuple(reversed(VARIANTS))
        for name in order:
            variant = by_name[name]
            server = run.Server(
                variant.server,
                dict(variant.env),
                results / f"server-spread-{name}.log",
                args.server_cpus,
                variant.prefix + "/detail/1",
            )
            try:
                run.check_same_bytes(reference, variant)
                samples = samples_of(server, run.BASE + variant.prefix + workload.path, args)
            finally:
                server.stop()
            processes.append({"process": number, "variant": name, "samples": samples})
            medians = statistics.median(sample["cpu_us_per_request"] for sample in samples)
            print(f"process {number + 1} {name:5} cpu {medians:6.0f} us/req", flush=True)

    bad = sum(sample["bad_responses"] for entry in processes for sample in entry["samples"])
    if bad:
        raise SystemExit(f"{bad} response(s) were not 2xx. The numbers of this run are not valid.")

    summary: dict[str, Any] = {}
    for name in VARIANTS:
        entries = [entry for entry in processes if entry["variant"] == name]
        every = [sample for entry in entries for sample in entry["samples"]]
        summary[name] = {
            "cpu_us_per_request": {
                "process_medians": spread(
                    [
                        statistics.median(s["cpu_us_per_request"] for s in entry["samples"])
                        for entry in entries
                    ]
                ),
                "every_run": spread([sample["cpu_us_per_request"] for sample in every]),
            },
            "requests_per_second": {
                "process_medians": spread(
                    [
                        statistics.median(s["requests_per_second"] for s in entry["samples"])
                        for entry in entries
                    ]
                ),
                "every_run": spread([sample["requests_per_second"] for sample in every]),
            },
        }
    savings = []
    for number in range(args.processes):
        cpu = {
            entry["variant"]: statistics.median(s["cpu_us_per_request"] for s in entry["samples"])
            for entry in processes
            if entry["process"] == number
        }
        savings.append(cpu["bolt"] - cpu["plan"])
    summary["saving_us_per_request"] = spread(savings)

    facts = run.conditions(args, run.offered(), plain=False, prepared=False)
    facts["load"] = (
        f"wrk in the server's container, on CPUs {args.load_cpus or 'any'}, {args.threads} threads, "
        f"{args.connections} connections; in each of {args.processes} fresh processes for each variant, "
        f"a 2 s warm-up and {args.runs} runs of {args.seconds} s"
    )
    document = {"conditions": facts, "summary": summary, "processes": processes}
    (results / f"{args.output}.json").write_text(json.dumps(document, indent=2) + "\n")
    report = markdown(document)
    (results / f"{args.output}.md").write_text(report)
    print("\n" + report)


def markdown(document: dict[str, Any]) -> str:
    summary = document["summary"]
    lines = [
        "# The spread across fresh processes",
        "",
        "Written by `bench/spread.py`. Do not edit by hand.",
        "",
    ]
    lines += ["| Condition | Value |", "| --- | --- |"]
    lines += [f"| {name} | {value} |" for name, value in document["conditions"].items()]
    lines += ["", "`GET /list?min_score=10`, the 10-row route. Lowest, median and highest.", ""]
    lines += ["| Figure | Across | Django-Bolt | Plan tier |", "| --- | --- | ---: | ---: |"]
    for figure, label, unit in (
        ("cpu_us_per_request", "Server CPU per request", " µs"),
        ("requests_per_second", "Requests per second", ""),
    ):
        for across, text in (
            ("process_medians", "the processes (median of each)"),
            ("every_run", "every run"),
        ):
            bolt, plan = summary["bolt"][figure][across], summary["plan"][figure][across]
            lines.append(f"| {label} | {text} | {fmt(bolt, unit)} | {fmt(plan, unit)} |")
    saving = summary["saving_us_per_request"]
    lines += [
        "",
        f"The saving in CPU for a request, process by process: {saving['lowest']:,.0f} to "
        f"{saving['highest']:,.0f} µs, median {saving['median']:,.0f} µs.",
    ]
    return "\n".join(lines) + "\n"


def fmt(values: dict[str, float], unit: str) -> str:
    return f"{values['lowest']:,.0f} / **{values['median']:,.0f}** / {values['highest']:,.0f}{unit}"


if __name__ == "__main__":
    main()
