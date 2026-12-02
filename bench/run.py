"""Measure plain Django-Bolt against the plan and the native tier of quickset.

    make bench                      (in the dev container, master environment)
    make bench-released             (the same, on django-bolt from PyPI)
    python bench/run.py --seconds 8 --connections 64

A variant runs only where Django-Bolt can serve it. A release of Django-Bolt
without native routes and event-loop reads gets two: plain Django-Bolt, and
the plan tier.

For each workload, every variant runs the same query and returns the same
bytes. The script checks that first, and stops if they differ. Then it loads
each route with `wrk` and reports the requests per second, the latency, and
the CPU time that the server process used for each request.

The numbers are for this machine and this setup. Read the conditions that the
script prints with them before you quote one.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "bench.settings")

HOST, PORT = "127.0.0.1", 8011
BASE = f"http://{HOST}:{PORT}"
ARTICLES = 2000
CLOCK_TICKS = os.sysconf("SC_CLK_TCK")


@dataclass(frozen=True)
class Workload:
    name: str
    title: str
    # The path after the variant, for example /list?min_score=10
    path: str


WORKLOADS = (
    Workload("list", "10 rows, filtered and ordered", "/list?min_score=10"),
    Workload("page", "100 rows", "/page?min_score=10"),
    Workload("detail", "1 row by primary key", "/detail/1234"),
)


@dataclass(frozen=True)
class Variant:
    name: str
    title: str
    prefix: str
    # Environment of the server process for this variant.
    env: tuple[tuple[str, str], ...] = ()
    # What the variant needs from Django-Bolt beyond a release: NATIVE or LOOP.
    needs: str = ""


NATIVE, LOOP = "native routes", "event-loop reads"
ON_LOOP = (("BENCH_ASYNC_ORM_ON_LOOP", "1"),)

VARIANTS = (
    Variant("bolt", "Django-Bolt", "/bolt"),
    Variant("plan", "quickset, plan tier", "/plan"),
    Variant("native", "quickset, native tier", "/native", needs=NATIVE),
    Variant("bolt-loop", "Django-Bolt, reads on its event loop", "/bolt", ON_LOOP, needs=LOOP),
    Variant("plan-loop", "quickset, plan tier, reads on the event loop", "/plan", ON_LOOP, needs=LOOP),
)


def offered() -> set[str]:
    """Return what this Django-Bolt has beyond a release: native routes, event-loop reads."""
    from django_bolt import BoltAPI

    from quickset.bolt_compat import has_native_routes

    features = set()
    if has_native_routes(BoltAPI):
        features.add(NATIVE)
    try:
        from django_bolt import async_orm
    except ImportError:
        return features
    if callable(getattr(async_orm, "fetch", None)):
        features.add(LOOP)
    return features


@dataclass
class Measurement:
    workload: str
    variant: str
    requests_per_second: float
    p50_ms: float
    p99_ms: float
    cpu_us_per_request: float
    # The slowest and the fastest run. The figures above are of the median run.
    lowest_requests_per_second: float
    highest_requests_per_second: float
    # Over every run of the route, not only the median one.
    bad_responses: int
    socket_errors: int


# ---------------------------------------------------------------------------
# The database


def prepare_database() -> None:
    """Create the benchmark database, its tables and its rows, once."""
    import django
    import psycopg
    from django.conf import settings

    database = settings.DATABASES["default"]
    with psycopg.connect(
        host=database["HOST"],
        port=database["PORT"],
        user=database["USER"],
        password=database["PASSWORD"],
        dbname="postgres",
        autocommit=True,
    ) as admin:
        exists = admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", [database["NAME"]]).fetchone()
        if not exists:
            admin.execute(f'CREATE DATABASE "{database["NAME"]}"')

    django.setup()
    from django.core.management import call_command

    call_command("migrate", run_syncdb=True, verbosity=0)
    seed()


def seed() -> None:
    import uuid

    from tests.project.models import Article, Author

    if Article.objects.count() == ARTICLES:
        return
    Article.objects.all().delete()
    Author.objects.all().delete()
    authors = Author.objects.bulk_create([Author(name=f"Author {number}") for number in range(20)])
    start = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)
    Article.objects.bulk_create(
        [
            Article(
                id=number,
                title=f"Article {number}: a title of an ordinary length",
                slug=f"article-{number}",
                body="A paragraph of body text that an API would return for a list. " * 3,
                score=number % 100,
                views=number * 7,
                rank=number % 50 if number % 5 else None,
                published=number % 4 != 0,
                created_at=start + datetime.timedelta(minutes=number, microseconds=number),
                published_on=(start + datetime.timedelta(days=number % 300)).date() if number % 6 else None,
                token=uuid.UUID(int=number * 2**64 + number),
                author=authors[number % len(authors)],
            )
            for number in range(1, ARTICLES + 1)
        ]
    )


# ---------------------------------------------------------------------------
# The server


class Server:
    """One `runbolt` process, with one server process inside."""

    def __init__(self, env: dict[str, str], log: Path, cpus: str) -> None:
        self.log = log
        self.process = subprocess.Popen(
            [
                *pinned(cpus),
                sys.executable,
                "bench/manage.py",
                "runbolt",
                "--host",
                HOST,
                "--port",
                str(PORT),
                "--no-admin",
            ],
            cwd=ROOT,
            env={**os.environ, **env},
            stdout=subprocess.DEVNULL,
            # A file, not a pipe: nobody reads a pipe here, and a full one would stall the server.
            stderr=log.open("w"),
        )
        self._wait_until_ready()

    def _wait_until_ready(self) -> None:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"runbolt stopped:\n{self.log.read_text(errors='replace')}")
            try:
                fetch("/bolt/detail/1")
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.2)
            else:
                return
        raise RuntimeError("runbolt did not answer within 60 seconds")

    def cpu_seconds(self) -> float:
        """The CPU time of the server and of each process that it started."""
        total = 0.0
        for pid in self._pids():
            try:
                fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            except FileNotFoundError:
                continue
            total += (int(fields[11]) + int(fields[12])) / CLOCK_TICKS
        return total

    def _pids(self) -> list[int]:
        pids, queue = [], [self.process.pid]
        while queue:
            pid = queue.pop()
            pids.append(pid)
            for task in Path(f"/proc/{pid}/task").glob("*/children"):
                queue.extend(int(child) for child in task.read_text().split())
        return pids

    def stop(self) -> None:
        self.process.terminate()
        try:
            self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.process.kill()


def fetch(path: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(BASE + path, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


# ---------------------------------------------------------------------------
# The load


def pinned(cpus: str) -> list[str]:
    """Return the command prefix that keeps a process on the CPUs ``cpus``, for example ``4-5``.

    The server, the load generator and the database each get their own CPUs,
    so that they do not take time from each other. An empty value pins nothing.
    """
    return ["taskset", "-c", cpus] if cpus and shutil.which("taskset") else []


def wrk(url: str, args: argparse.Namespace, seconds: int) -> tuple[float, float, float, int, int, int]:
    """Run wrk once.

    Return requests/s, p50 ms, p99 ms, the request count, the responses that
    were not 2xx or 3xx, and the socket errors (connect, read, write, timeout).
    """
    output = subprocess.run(
        [
            *pinned(args.load_cpus),
            "wrk",
            f"-t{args.threads}",
            f"-c{args.connections}",
            f"-d{seconds}s",
            "--latency",
            url,
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    rate = float(re.search(r"Requests/sec:\s+([\d.]+)", output).group(1))
    requests = int(re.search(r"(\d+) requests in", output).group(1))
    bad_status = sum(int(count) for count in re.findall(r"Non-2xx or 3xx responses: (\d+)", output))
    socket_errors = sum(
        sum(map(int, found))
        for found in re.findall(r"connect (\d+), read (\d+), write (\d+), timeout (\d+)", output)
    )
    return rate, latency(output, "50%"), latency(output, "99%"), requests, bad_status, socket_errors


def latency(output: str, percentile: str) -> float:
    value, unit = re.search(rf"{re.escape(percentile)}\s+([\d.]+)(us|ms|s)", output).groups()
    return float(value) * {"us": 0.001, "ms": 1.0, "s": 1000.0}[unit]


def measure(server: Server, workload: Workload, variant: Variant, args: argparse.Namespace) -> Measurement:
    url = BASE + variant.prefix + workload.path
    wrk(url, args, seconds=2)  # warm up: connections, prepared statements, caches
    runs = []
    for _ in range(args.runs):
        cpu_before = server.cpu_seconds()
        rate, p50, p99, requests, bad_status, socket_errors = wrk(url, args, args.seconds)
        cpu = server.cpu_seconds() - cpu_before
        runs.append((rate, p50, p99, cpu / requests * 1e6, bad_status, socket_errors))
    rates = sorted(run[0] for run in runs)
    median = sorted(runs)[len(runs) // 2]
    return Measurement(
        workload.name,
        variant.name,
        *median[:4],
        lowest_requests_per_second=rates[0],
        highest_requests_per_second=rates[-1],
        bad_responses=sum(run[4] for run in runs),
        socket_errors=sum(run[5] for run in runs),
    )


def check_same_bytes(reference: dict[str, bytes], variant: Variant) -> None:
    """Stop unless this variant answers each workload with the bytes of the first variant."""
    for workload in WORKLOADS:
        status, body = fetch(variant.prefix + workload.path)
        if status != 200:
            raise SystemExit(f"{variant.name} answers {status} for {workload.path}")
        expected = reference.setdefault(workload.name, body)
        if body != expected:
            raise SystemExit(
                f"{variant.name} answers {workload.path} with other bytes than {VARIANTS[0].name}"
            )


def settings_of(args: argparse.Namespace) -> dict[str, int | bool]:
    """Return how the run was made, as values that the charts can read."""
    return {
        "seconds": args.seconds,
        "runs": args.runs,
        "connections": args.connections,
        "pinned": bool(args.server_cpus),
    }


# ---------------------------------------------------------------------------
# The report


def conditions(args: argparse.Namespace, features: set[str]) -> dict[str, str]:
    import django
    import msgspec
    import psycopg

    def version_of(package: str) -> str:
        from importlib.metadata import version

        return version(package)

    return {
        "date": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "machine": f"{platform.machine()}, {os.cpu_count()} CPUs visible, {platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "django": django.get_version(),
        "django-bolt": (
            f"{version_of('django-bolt')} at {os.environ.get('BOLT_MASTER_REF', 'unknown')[:12]} (master)"
            if features
            else f"{version_of('django-bolt')} (the release on PyPI)"
        ),
        "msgspec": msgspec.__version__,
        "psycopg": psycopg.__version__,
        "server": f"runbolt, 1 process, on CPUs {args.server_cpus or 'any'}"
        + ("; native executor with 2 threads and 8 connections" if NATIVE in features else ""),
        "database": "PostgreSQL 17 in a second container, "
        + ("on its own CPUs (compose.bench.yaml)" if args.server_cpus else "on the same CPUs as the server")
        + f", {ARTICLES} articles",
        "load": f"wrk in the server's container, on CPUs {args.load_cpus or 'any'}, {args.threads} threads, "
        f"{args.connections} connections, {args.seconds} s for each run, median of {args.runs} runs",
        "access log": "off for every variant",
    }


NOT_PINNED = (
    "The CPUs were not pinned in this run: the server, wrk and PostgreSQL shared them. "
    "The figures are lower and less steady than those of a pinned run."
)


def markdown(measurements: list[Measurement], facts: dict[str, str], pinned: bool) -> str:
    lines = ["# Benchmark results", "", "Written by `bench/run.py`. Do not edit by hand.", ""]
    if not pinned:
        lines += [NOT_PINNED, ""]
    lines += ["| Condition | Value |", "| --- | --- |"]
    lines += [f"| {name} | {value} |" for name, value in facts.items()]
    titles = {variant.name: variant.title for variant in VARIANTS}
    for workload in WORKLOADS:
        rows = [m for m in measurements if m.workload == workload.name]
        base = next(m for m in rows if m.variant == VARIANTS[0].name)
        lines += ["", f"## {workload.title}", "", f"`GET {workload.path}`", ""]
        lines += [
            "| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |"
        ]
        lines += ["| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for m in rows:
            lines.append(
                f"| {titles[m.variant]} | {m.requests_per_second:,.0f} "
                f"| {m.lowest_requests_per_second:,.0f} to {m.highest_requests_per_second:,.0f} "
                f"| {m.requests_per_second / base.requests_per_second:.2f}x "
                f"| {m.p50_ms:.2f} ms | {m.p99_ms:.2f} ms | {m.cpu_us_per_request:,.0f} µs |"
            )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--seconds", type=int, default=8, help="the length of each run")
    parser.add_argument("--runs", type=int, default=5, help="runs for each route; the median is reported")
    parser.add_argument("--connections", type=int, default=64)
    parser.add_argument("--threads", type=int, default=2, help="the threads of wrk")
    parser.add_argument("--server-cpus", default="0-3", help="the CPUs of the server; empty to pin nothing")
    parser.add_argument("--load-cpus", default="4-5", help="the CPUs of wrk; empty to pin nothing")
    parser.add_argument("--output", default="latest", help="the name of the result files in bench/results")
    args = parser.parse_args()

    prepare_database()
    features = offered()
    variants = [variant for variant in VARIANTS if not variant.needs or variant.needs in features]
    for variant in VARIANTS:
        if variant not in variants:
            print(f"skipped {variant.name}: this Django-Bolt has no {variant.needs}", flush=True)
    measurements: list[Measurement] = []
    reference: dict[str, bytes] = {}
    results = ROOT / "bench" / "results"
    results.mkdir(exist_ok=True)
    for number, env in enumerate(dict.fromkeys(variant.env for variant in variants)):
        server = Server(dict(env), results / f"server-{number}.log", args.server_cpus)
        try:
            for variant in (variant for variant in variants if variant.env == env):
                check_same_bytes(reference, variant)
                for workload in WORKLOADS:
                    measurement = measure(server, workload, variant, args)
                    measurements.append(measurement)
                    print(
                        f"{workload.name:7} {variant.name:10} {measurement.requests_per_second:>9,.0f} req/s  "
                        f"p50 {measurement.p50_ms:6.2f} ms  p99 {measurement.p99_ms:7.2f} ms  "
                        f"cpu {measurement.cpu_us_per_request:6.0f} us/req  "
                        f"bad responses {measurement.bad_responses}  socket errors {measurement.socket_errors}",
                        flush=True,
                    )
        finally:
            server.stop()
        problems = [line for line in server.log.read_text(errors="replace").splitlines() if "ERROR" in line]
        if problems:
            print(
                f"{len(problems)} error line(s) in {server.log.name}, the first:\n  {problems[0]}", flush=True
            )

    bad = sum(measurement.bad_responses for measurement in measurements)
    if bad:
        raise SystemExit(f"{bad} response(s) were not 2xx. The numbers of this run are not valid.")

    facts = conditions(args, features)
    document = {
        "conditions": facts,
        "settings": settings_of(args),
        "measurements": [asdict(m) for m in measurements],
    }
    (results / f"{args.output}.json").write_text(json.dumps(document, indent=2) + "\n")
    report = markdown(measurements, facts, pinned=bool(args.server_cpus))
    (results / f"{args.output}.md").write_text(report)
    print("\n" + report)


if __name__ == "__main__":
    main()
