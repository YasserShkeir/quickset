"""Latency at a steady load, below the most that a server can answer.

    make bench-latency       (django-bolt from PyPI: plain Django-Bolt and the plan tier)

bench/run.py keeps 64 connections busy and lets the rate of requests vary,
so it reports how much one process can answer. A reader asked for the other
view: the latency at a fixed rate, such as 1,000 requests a second, where the
server is not saturated. This sends the 10-row route at each ``--rates`` with
oha, which holds the rate and corrects for coordinated omission (a request
that waits for a slow one is counted from when it should have been sent).

For each variant and rate: a 5-second warm-up at that rate, then
``--seconds`` of measurement. The report gives p50, p95 and p99, the rate
that was reached, and the server CPU for a request.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench import run

ROOT = Path(__file__).resolve().parent.parent
VARIANTS = ("bolt", "plan")


def oha_format_flags() -> list[str]:
    usage = subprocess.run(["oha", "--help"], capture_output=True, text=True, check=True).stdout
    return ["--output-format", "json"] if "--output-format" in usage else ["--json"]


def oha(url: str, rate: int, seconds: int, args: argparse.Namespace, flags: list[str]) -> dict[str, Any]:
    output = subprocess.run(
        [
            *run.pinned(args.load_cpus),
            "oha",
            "-z",
            f"{seconds}s",
            "-q",
            str(rate),
            "-c",
            str(args.connections),
            "--latency-correction",
            "--no-tui",
            *flags,
            url,
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(output)


def measure(
    server: run.Server, url: str, rate: int, args: argparse.Namespace, flags: list[str]
) -> dict[str, Any]:
    oha(url, rate, 5, args, flags)  # warm up at the same rate
    cpu_before = server.cpu_seconds()
    report = oha(url, rate, args.seconds, args, flags)
    cpu = server.cpu_seconds() - cpu_before
    statuses = {int(code): count for code, count in report.get("statusCodeDistribution", {}).items()}
    error_kinds = report.get("errorDistribution", {})
    # oha stops the requests that are still in flight when the time is up, and
    # counts them as errors. They are not answers of the server.
    cut_off = sum(count for kind, count in error_kinds.items() if "deadline" in kind)
    errors = sum(error_kinds.values()) - cut_off
    answered = sum(statuses.values())
    percentiles = report["latencyPercentiles"]
    return {
        "rate": rate,
        "reached_per_second": report["summary"]["requestsPerSec"],
        "p50_ms": percentiles["p50"] * 1000,
        "p95_ms": percentiles["p95"] * 1000,
        "p99_ms": percentiles["p99"] * 1000,
        "cpu_us_per_request": cpu / answered * 1e6 if answered else None,
        "not_2xx": sum(count for code, count in statuses.items() if not 200 <= code < 300),
        "errors": errors,
        "cut_off_at_the_end": cut_off,
        "error_kinds": error_kinds,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--rates", default="1000,2000,2500", help="requests a second, comma-separated")
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--connections", type=int, default=64)
    parser.add_argument("--threads", type=int, default=2, help="unused; kept for the conditions table")
    parser.add_argument("--runs", type=int, default=1, help="unused; kept for the conditions table")
    parser.add_argument("--server-cpus", default="0-3")
    parser.add_argument("--load-cpus", default="4-5")
    parser.add_argument("--output", default="latency")
    args = parser.parse_args()
    rates = [int(rate) for rate in args.rates.split(",") if rate.strip()]

    run.prepare_database()
    flags = oha_format_flags()
    by_name = {variant.name: variant for variant in run.VARIANTS}
    workload = run.WORKLOADS[0]
    results = ROOT / "bench" / "results"
    results.mkdir(exist_ok=True)
    reference: dict[str, bytes] = {}
    measurements = []
    for name in VARIANTS:
        variant = by_name[name]
        server = run.Server(
            variant.server,
            dict(variant.env),
            results / f"server-latency-{name}.log",
            args.server_cpus,
            variant.prefix + "/detail/1",
        )
        try:
            run.check_same_bytes(reference, variant)
            for rate in rates:
                found = measure(server, run.BASE + variant.prefix + workload.path, rate, args, flags)
                found["variant"] = name
                measurements.append(found)
                print(
                    f"{name:5} {rate:>6,} req/s  reached {found['reached_per_second']:>8,.0f}  "
                    f"p50 {found['p50_ms']:7.2f} ms  p95 {found['p95_ms']:8.2f} ms  p99 {found['p99_ms']:8.2f} ms",
                    flush=True,
                )
        finally:
            server.stop()

    bad = sum(found["not_2xx"] + found["errors"] for found in measurements)
    if bad:
        raise SystemExit(f"{bad} request(s) failed or were not 2xx. The numbers of this run are not valid.")

    version = subprocess.run(["oha", "--version"], capture_output=True, text=True, check=True).stdout.strip()
    facts = run.conditions(args, run.offered(), plain=False, prepared=False)
    facts["load"] = (
        f"{version} in the server's container, on CPUs {args.load_cpus or 'any'}, {args.connections} connections, "
        f"a fixed rate with latency correction; for each rate a 5 s warm-up and {args.seconds} s measured"
    )
    document = {"conditions": facts, "measurements": measurements}
    (results / f"{args.output}.json").write_text(json.dumps(document, indent=2) + "\n")
    report = markdown(document)
    (results / f"{args.output}.md").write_text(report)
    print("\n" + report)


def markdown(document: dict[str, Any]) -> str:
    lines = ["# Latency at a fixed rate", "", "Written by `bench/latency.py`. Do not edit by hand.", ""]
    lines += ["| Condition | Value |", "| --- | --- |"]
    lines += [f"| {name} | {value} |" for name, value in document["conditions"].items()]
    lines += ["", "`GET /list?min_score=10`, the 10-row route.", ""]
    lines += [
        "| Rate asked | Variant | Rate reached | p50 | p95 | p99 | Server CPU per request |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    titles = {"bolt": "Django-Bolt", "plan": "quickset, plan tier"}
    for found in sorted(document["measurements"], key=lambda m: (m["rate"], m["variant"])):
        cpu = f"{found['cpu_us_per_request']:,.0f} µs" if found["cpu_us_per_request"] else "—"
        lines.append(
            f"| {found['rate']:,} | {titles[found['variant']]} | {found['reached_per_second']:,.0f} "
            f"| {found['p50_ms']:.2f} ms | {found['p95_ms']:.2f} ms | {found['p99_ms']:.2f} ms | {cpu} |"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
