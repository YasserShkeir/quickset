# Benchmarks

`make bench` runs `bench/run.py` in the dev container. It writes
`bench/results/latest.json` and `bench/results/latest.md`. Then `make figures`
draws the charts (`bench/chart.py`) and the diagrams of the README
(`bench/diagrams.py`) in `docs/assets/`. Every figure in them comes from the
JSON file. The tables under "Results" are a copy of `latest.md`, which
the workflow "Benchmark" wrote (machine 1), with Django alone as a sixth variant.

`make bench-released` runs only the two variants that every supported
django-bolt can serve: plain Django-Bolt, and the plan tier on a thread. It
writes `bench/results/released.json` and `released.md`.

**The results are from two setups.** Those under "Results" are from 27 December
2026, on django-bolt 0.14.0 from PyPI, on machines of GitHub Actions. All the
others are from 2 to 9 December 2026, on one laptop: "On Django-Bolt's master
branch" on a commit of that branch, and the rest on release 0.13.0. Compare
figures within one setup only.

`make bench-django` measures Django alone, with no Django-Bolt, next to the
django-bolt that PyPI has: the same three queries as plain Django views
(`bench/plain_django.py`), on gunicorn and on uvicorn. It writes
`bench/results/django.json` and `django.md`.

`make bench-prepared` asks what a prepared statement in PostgreSQL saves, next
to what the plan tier saves: plain Django, Django-Bolt and the plan tier, each
with prepared statements off and on, and plain Django views whose SQL is fixed
once. It writes `bench/results/prepared.json` and `prepared.md`.

`make bench-stages`, `make bench-spread` and `make bench-latency` answer three
questions from readers: where the time of one request goes, how steady the
CPU figure is across fresh processes, and the latency at a fixed rate. Each
writes `bench/results/<name>.json` and `<name>.md`.

## What is compared

Each workload is one query with one response, served by the
same server in five ways. The run under "Results" has Django alone too:

| Variant | What serves the route |
| --- | --- |
| Django alone, gunicorn, 1 sync worker | The same query as a plain Django view, with no Django-Bolt. |
| Django-Bolt | A plain handler that returns the QuerySet, as the Django-Bolt documentation writes it. |
| Django-Bolt, reads on its event loop | The same, with `BOLT_ASYNC_ORM_ON_LOOP = True`: Rust sends the query, so no thread waits for the database. Django-Bolt 0.14.0 or later. |
| quickset, plan tier | The recorded statement, on Django's connection, on a thread. |
| quickset, plan tier, reads on the event loop | The recorded statement, sent through the same event-loop path. |
| quickset, native tier | The recorded statement, from the Rust executor. No Python runs for the request. |

Before it measures anything, the script requests each workload from every
variant and stops unless the bodies are byte for byte the same.

## How to read the numbers

- **Everything runs on one machine**: the server, the load generator and
  PostgreSQL. Under "Results" that is a virtual machine of GitHub Actions with
  four CPUs. In the other sections it is Docker Desktop on an Apple-silicon
  MacBook. The numbers compare the variants with each other. They say nothing
  about another machine, and they are not production measurements.
- **One server process.** The Python variants are bound to about one core by
  the GIL. The native tier is not: its executor has two threads of its own.
  Part of its lead in requests per second is that. *Server CPU per request* is
  the fairer column, because it counts the work and not the parallelism.
- **Server CPU per request** is the CPU time of the `runbolt` process and its
  children, divided by the requests. The CPU of PostgreSQL is not in it, and it
  is the same query for every variant.
- **The access log is off** for every variant. A native route writes none, so
  the Python routes do not pay for one.
- **p99 is noisy** here, because everything shares one machine. Do not compare
  two p99 values that are close.
- **The CPUs are pinned**: on the laptop the server on four, the load generator
  on two, PostgreSQL on five others, and on GitHub's machines two, one and one. Without pinning, the same script gave lower
  figures for every variant and a wider spread, because the three compete. The
  column "Slowest to fastest run" shows the spread of the five runs. Pinning
  needs 11 CPUs in Docker. With fewer, `make bench` runs without it and says
  so in its report.

## Results

These are from 27 December 2026, on the releases that PyPI has: django-bolt
0.14.0 and Django 6.1.4. The machine is a runner of GitHub Actions with four
arm64 CPUs (Neoverse-N2): two for the server, one for wrk and one for
PostgreSQL. [The run is public](https://github.com/YasserShkeir/quickset/actions/runs/52098818667),
and `.github/workflows/bench.yml` repeats it.

<!-- results:start -->
| Condition | Value |
| --- | --- |
| date | 2026-12-27 11:19 UTC |
| machine | aarch64, 4 CPUs visible, Linux 7.0.0-1020-azure |
| python | 3.13.18 |
| django | 6.1.4 |
| django-bolt | 0.14.0 (from PyPI) |
| msgspec | 0.23.0 |
| psycopg | 3.3.11 |
| server | 1 process for each variant, on CPUs 0-1; Django-Bolt with runbolt; native executor with 2 threads and 8 connections; plain Django with gunicorn 27.0.1 and uvicorn 0.58.0, no middleware, a connection that stays open (a pool for the async views) |
| database | PostgreSQL 17 in a second container, on its own CPUs (compose.bench.yaml), 2000 articles |
| load | wrk in the server's container, on CPUs 2, 1 threads, 64 connections, 8 s for each run, median of 5 runs |
| access log | off for every variant |

### 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 772 | 770 to 776 | 0.63x | 81.10 ms | 92.94 ms | 1,099 µs |
| Django-Bolt | 1,223 | 1,216 to 1,237 | 1.00x | 49.43 ms | 89.49 ms | 954 µs |
| quickset, plan tier | 2,834 | 2,803 to 2,903 | 2.32x | 21.22 ms | 38.91 ms | 456 µs |
| quickset, native tier | 8,784 | 8,760 to 8,839 | 7.18x | 7.09 ms | 10.23 ms | 115 µs |
| Django-Bolt, reads on its event loop | 1,508 | 1,503 to 1,642 | 1.23x | 41.95 ms | 58.25 ms | 663 µs |
| quickset, plan tier, reads on the event loop | 5,541 | 5,526 to 5,566 | 4.53x | 11.37 ms | 20.43 ms | 181 µs |

### 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 593 | 582 to 594 | 0.68x | 105.71 ms | 117.38 ms | 1,441 µs |
| Django-Bolt | 866 | 860 to 878 | 1.00x | 66.88 ms | 112.20 ms | 1,312 µs |
| quickset, plan tier | 1,431 | 1,421 to 1,448 | 1.65x | 41.48 ms | 74.74 ms | 861 µs |
| quickset, native tier | 3,142 | 3,140 to 3,147 | 3.63x | 19.87 ms | 25.95 ms | 205 µs |
| Django-Bolt, reads on its event loop | 950 | 944 to 959 | 1.10x | 67.31 ms | 79.81 ms | 1,052 µs |
| quickset, plan tier, reads on the event loop | 1,862 | 1,854 to 1,875 | 2.15x | 34.06 ms | 41.93 ms | 537 µs |

### 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 900 | 894 to 904 | 0.63x | 69.78 ms | 80.65 ms | 951 µs |
| Django-Bolt | 1,423 | 1,417 to 1,455 | 1.00x | 42.72 ms | 79.53 ms | 837 µs |
| quickset, plan tier | 3,436 | 3,425 to 3,460 | 2.41x | 17.54 ms | 32.27 ms | 388 µs |
| quickset, native tier | 9,171 | 9,122 to 9,205 | 6.44x | 6.83 ms | 9.82 ms | 94 µs |
| Django-Bolt, reads on its event loop | 2,202 | 2,175 to 2,222 | 1.55x | 28.50 ms | 39.30 ms | 455 µs |
| quickset, plan tier, reads on the event loop | 7,304 | 7,168 to 7,316 | 5.13x | 8.66 ms | 15.01 ms | 137 µs |
<!-- results:end -->

### The same run on three machines

The workflow runs everything three times, each time on a machine of its own.
The tables above are the first machine. `bench/results/github-2.md` and
`github-3.md` are the others. Requests per second, next to plain Django-Bolt on
the same machine, lowest to highest of the three:

| Variant | 10 rows | 100 rows | 1 row by its key | CPU per request, 10 rows |
| --- | ---: | ---: | ---: | ---: |
| Django alone, 1 sync worker | 0.6x | 0.7x | 0.6x | 1,099 to 1,156 µs |
| Django-Bolt, reads on its event loop | 1.2 to 1.3x | 1.1 to 1.2x | 1.5 to 1.6x | 652 to 666 µs |
| quickset, plan tier | 2.3x | 1.6 to 1.7x | 2.3 to 2.5x | 456 to 473 µs |
| quickset, plan tier, reads on the event loop | 4.5 to 4.8x | 2.1 to 2.3x | 5.1 to 5.4x | 173 to 181 µs |
| quickset, native tier | 7.2 to 7.5x | 3.6 to 3.8x | 6.4 to 7.2x | 115 to 121 µs |
| Django-Bolt | 1.0x | 1.0x | 1.0x | 954 to 976 µs |

## On Django-Bolt's master branch, on a laptop

Django-Bolt's event-loop reads and native routes were first measured here on
2 December 2026, before release 0.14.0 had them. The files are
`bench/results/master.json` and `master.md`.

<!-- master:start -->
| Condition | Value |
| --- | --- |
| date | 2026-12-02 17:50 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| django-bolt | 0.13.0 at f42ed9e45250 (master) |
| msgspec | 0.23.0 |
| psycopg | 3.3.9 |
| server | runbolt, 1 process, on CPUs 0-3; native executor with 2 threads and 8 connections |
| database | PostgreSQL 17 in a second container, on its own CPUs (compose.yaml), 2000 articles |
| load | wrk in the server's container, on CPUs 4-5, 2 threads, 64 connections, 8 s for each run, median of 5 runs |
| access log | off for every variant |

### 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 2,915 | 2,868 to 2,950 | 1.00x | 21.50 ms | 33.34 ms | 391 µs |
| quickset, plan tier | 5,281 | 5,018 to 5,292 | 1.81x | 11.16 ms | 23.02 ms | 237 µs |
| quickset, native tier | 55,601 | 51,849 to 57,386 | 19.08x | 1.09 ms | 3.84 ms | 42 µs |
| Django-Bolt, reads on its event loop | 4,209 | 4,186 to 4,273 | 1.44x | 14.73 ms | 19.60 ms | 238 µs |
| quickset, plan tier, reads on the event loop | 14,713 | 11,798 to 15,502 | 5.05x | 3.97 ms | 12.27 ms | 68 µs |

### 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 1,913 | 1,849 to 2,006 | 1.00x | 31.83 ms | 50.64 ms | 611 µs |
| quickset, plan tier | 2,703 | 1,856 to 2,810 | 1.41x | 21.79 ms | 41.82 ms | 465 µs |
| quickset, native tier | 23,816 | 22,927 to 24,828 | 12.45x | 2.59 ms | 4.65 ms | 106 µs |
| Django-Bolt, reads on its event loop | 2,369 | 2,276 to 2,465 | 1.24x | 27.06 ms | 40.11 ms | 423 µs |
| quickset, plan tier, reads on the event loop | 3,934 | 3,841 to 4,003 | 2.06x | 15.81 ms | 28.30 ms | 254 µs |

### 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 3,307 | 3,240 to 3,400 | 1.00x | 18.87 ms | 30.61 ms | 349 µs |
| quickset, plan tier | 6,072 | 5,868 to 6,134 | 1.84x | 9.77 ms | 19.33 ms | 211 µs |
| quickset, native tier | 67,004 | 62,226 to 68,425 | 20.26x | 0.91 ms | 3.47 ms | 34 µs |
| Django-Bolt, reads on its event loop | 5,564 | 5,103 to 5,883 | 1.68x | 10.85 ms | 24.80 ms | 180 µs |
| quickset, plan tier, reads on the event loop | 23,689 | 23,298 to 24,277 | 7.16x | 2.53 ms | 4.72 ms | 42 µs |
<!-- master:end -->

## On Django-Bolt 0.13.0

<!-- released:start -->
| Condition | Value |
| --- | --- |
| date | 2026-12-02 19:21 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| django-bolt | 0.13.0 (the release on PyPI) |
| msgspec | 0.23.0 |
| psycopg | 3.3.9 |
| server | runbolt, 1 process, on CPUs 0-3 |
| database | PostgreSQL 17 in a second container, on its own CPUs (compose.bench.yaml), 2000 articles |
| load | wrk in the server's container, on CPUs 4-5, 2 threads, 64 connections, 8 s for each run, median of 5 runs |
| access log | off for every variant |

### 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 2,745 | 2,632 to 2,858 | 1.00x | 22.50 ms | 40.46 ms | 416 µs |
| quickset, plan tier | 5,499 | 5,430 to 5,520 | 2.00x | 10.88 ms | 21.53 ms | 226 µs |

### 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 1,790 | 1,476 to 1,927 | 1.00x | 32.96 ms | 71.76 ms | 654 µs |
| quickset, plan tier | 2,888 | 2,855 to 2,894 | 1.61x | 20.45 ms | 38.20 ms | 430 µs |

### 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 3,470 | 3,451 to 3,480 | 1.00x | 18.09 ms | 31.92 ms | 333 µs |
| quickset, plan tier | 6,154 | 5,956 to 6,235 | 1.77x | 9.65 ms | 19.56 ms | 206 µs |
<!-- released:end -->

## Django alone

What does Django-Bolt give over Django with no Django-Bolt? The same three
queries are plain Django views here, served three ways by one process each:
gunicorn with one sync worker, gunicorn with one worker of eight threads, and
uvicorn with async views. Django-Bolt 0.13.0 runs in the same run, as the
reference.

Django gets its best case:

- no middleware;
- a database connection that stays open between requests, or a connection pool
  for the async views;
- the QuerySet read with `.values()`, as Django-Bolt reads one, so no model
  instance is built;
- msgspec for the JSON, so the bytes are the same as for every other variant.

A project with middleware, model instances or Django REST Framework serializers
does more work for a request than these views do. That was not measured.

<!-- django:start -->
| Condition | Value |
| --- | --- |
| date | 2026-12-02 22:38 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| django-bolt | 0.13.0 (the release on PyPI) |
| msgspec | 0.23.0 |
| psycopg | 3.3.9 |
| server | 1 process for each variant, on CPUs 0-3; Django-Bolt with runbolt; plain Django with gunicorn 27.0.1 and uvicorn 0.55.0, no middleware, a connection that stays open (a pool for the async views) |
| database | PostgreSQL 17 in a second container, on its own CPUs (compose.bench.yaml), 2000 articles |
| load | wrk in the server's container, on CPUs 4-5, 2 threads, 64 connections, 8 s for each run, median of 5 runs |
| access log | off for every variant |

### 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 1,875 | 1,666 to 1,978 | 0.68x | 31.05 ms | 88.64 ms | 445 µs |
| Django alone, gunicorn, 1 worker with 8 threads | 1,856 | 1,643 to 1,879 | 0.68x | 33.89 ms | 44.37 ms | 651 µs |
| Django alone, uvicorn, async views | 1,020 | 1,019 to 1,024 | 0.37x | 61.42 ms | 83.83 ms | 1,096 µs |
| Django-Bolt | 2,743 | 2,694 to 2,841 | 1.00x | 22.49 ms | 46.89 ms | 419 µs |

### 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 1,513 | 1,468 to 1,524 | 0.77x | 41.48 ms | 58.64 ms | 558 µs |
| Django alone, gunicorn, 1 worker with 8 threads | 1,344 | 1,315 to 1,359 | 0.69x | 45.96 ms | 80.18 ms | 908 µs |
| Django alone, uvicorn, async views | 671 | 646 to 852 | 0.34x | 85.68 ms | 213.50 ms | 1,689 µs |
| Django-Bolt | 1,960 | 1,879 to 1,995 | 1.00x | 31.45 ms | 55.90 ms | 595 µs |

### 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 2,513 | 2,487 to 2,534 | 0.74x | 25.00 ms | 33.57 ms | 336 µs |
| Django alone, gunicorn, 1 worker with 8 threads | 2,137 | 2,102 to 2,148 | 0.63x | 29.54 ms | 36.07 ms | 577 µs |
| Django alone, uvicorn, async views | 948 | 783 to 970 | 0.28x | 60.81 ms | 257.77 ms | 1,183 µs |
| Django-Bolt | 3,387 | 3,364 to 3,410 | 1.00x | 18.43 ms | 34.87 ms | 341 µs |
<!-- django:end -->

## Prepared statements

A prepared statement lets PostgreSQL parse and plan a statement once for a
connection. Is that the saving of the plan tier? `make bench-prepared` measures
the two, apart and together.

- **Prepared statements, by Django's own switch.** By default Django binds
  values on the client and prepares nothing. With `"server_side_binding": True`
  and `"prepare_threshold": 0` in the `OPTIONS` of the database, psycopg
  prepares each statement the first time a connection runs it. Django still
  builds and compiles the QuerySet for every request. This is measured under
  plain Django, under Django-Bolt and under the plan tier.
- **The SQL fixed once.** Plain Django views that compile each QuerySet when
  the process starts. For a request they bind the value and read the rows, and
  the ORM builds nothing (`bench/plain_django.py`, "the SQL fixed once"). This
  is what a prepared-statement extension for the ORM does, written by hand. It
  is measured with the statement prepared in PostgreSQL and without.

Two such extensions were tried first. Neither runs on this stack (Python 3.13,
Django 6.1, psycopg 3): django-prepared-query 0.3.1, of 2018, does not import
on Python 3.10 or later, and django-query-preparer 1.0.1, of 2020, imports
psycopg2 and fails when it compiles a QuerySet on Django 6.1.

The views with fixed SQL are not right for every value. They keep one
statement, and Django writes other SQL for some values (see "Why a route can
have several statements" in [DESIGN.md](DESIGN.md)). They are here to show
what the approach can save.

**This run was made while the laptop was in use**, so its figures are lower and
less steady than those of the other runs: Django-Bolt answered 2,405 requests a
second on the 10-row route here, and 2,743 in the run under "Django alone".
Compare the rows of these tables with each other, and not with another table.

<!-- prepared:start -->
| Condition | Value |
| --- | --- |
| date | 2026-12-03 16:09 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| django-bolt | 0.13.0 (the release on PyPI) |
| msgspec | 0.23.0 |
| psycopg | 3.3.9 |
| server | 1 process for each variant, on CPUs 0-3; Django-Bolt with runbolt; plain Django with gunicorn 27.0.1 and uvicorn 0.55.0, no middleware, a connection that stays open (a pool for the async views) |
| database | PostgreSQL 17 in a second container, on its own CPUs (compose.bench.yaml), 2000 articles |
| load | wrk in the server's container, on CPUs 4-5, 2 threads, 64 connections, 8 s for each run, median of 5 runs |
| access log | off for every variant |
| prepared statements | only where a variant says so: `server_side_binding` and `prepare_threshold = 0` in Django's database OPTIONS, so psycopg prepares each statement once for a connection. Django's default, in every other variant, is to bind on the client and to prepare nothing |

### 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 1,927 | 1,658 to 2,069 | 0.80x | 30.89 ms | 92.89 ms | 435 µs |
| Django alone, statements prepared in PostgreSQL | 2,206 | 2,166 to 2,208 | 0.92x | 28.42 ms | 33.84 ms | 401 µs |
| Django alone, SQL fixed once (no ORM for a request) | 3,204 | 2,651 to 3,421 | 1.33x | 18.68 ms | 75.61 ms | 228 µs |
| Django alone, SQL fixed once and prepared in PostgreSQL | 3,313 | 3,200 to 3,495 | 1.38x | 17.24 ms | 84.13 ms | 244 µs |
| Django-Bolt | 2,405 | 2,253 to 2,595 | 1.00x | 24.57 ms | 73.53 ms | 474 µs |
| quickset, plan tier | 4,812 | 4,074 to 5,289 | 2.00x | 11.44 ms | 28.90 ms | 261 µs |
| Django-Bolt, statements prepared in PostgreSQL | 2,588 | 2,418 to 2,753 | 1.08x | 23.39 ms | 60.46 ms | 440 µs |
| quickset, plan tier, statements prepared in PostgreSQL | 5,129 | 4,964 to 5,210 | 2.13x | 11.27 ms | 29.59 ms | 244 µs |

### 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 1,383 | 1,083 to 1,454 | 0.84x | 43.68 ms | 92.55 ms | 608 µs |
| Django alone, statements prepared in PostgreSQL | 1,493 | 1,484 to 1,519 | 0.90x | 41.60 ms | 53.66 ms | 574 µs |
| Django alone, SQL fixed once (no ORM for a request) | 1,855 | 1,750 to 2,061 | 1.12x | 31.17 ms | 314.62 ms | 413 µs |
| Django alone, SQL fixed once and prepared in PostgreSQL | 1,774 | 1,680 to 2,009 | 1.07x | 31.81 ms | 158.40 ms | 447 µs |
| Django-Bolt | 1,655 | 1,588 to 1,708 | 1.00x | 35.66 ms | 80.96 ms | 705 µs |
| quickset, plan tier | 2,482 | 1,742 to 2,759 | 1.50x | 21.98 ms | 85.07 ms | 507 µs |
| Django-Bolt, statements prepared in PostgreSQL | 1,648 | 1,556 to 1,736 | 1.00x | 35.65 ms | 99.73 ms | 703 µs |
| quickset, plan tier, statements prepared in PostgreSQL | 2,469 | 2,141 to 2,636 | 1.49x | 22.63 ms | 58.48 ms | 508 µs |

### 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 2,223 | 1,756 to 2,365 | 0.75x | 26.17 ms | 84.28 ms | 376 µs |
| Django alone, statements prepared in PostgreSQL | 2,425 | 1,896 to 2,540 | 0.82x | 24.19 ms | 134.59 ms | 364 µs |
| Django alone, SQL fixed once (no ORM for a request) | 3,702 | 3,248 to 3,943 | 1.25x | 15.55 ms | 211.53 ms | 207 µs |
| Django alone, SQL fixed once and prepared in PostgreSQL | 4,275 | 3,066 to 4,314 | 1.45x | 14.64 ms | 27.26 ms | 191 µs |
| Django-Bolt | 2,959 | 2,722 to 2,967 | 1.00x | 20.48 ms | 59.64 ms | 391 µs |
| quickset, plan tier | 6,057 | 4,899 to 6,214 | 2.05x | 9.71 ms | 20.40 ms | 210 µs |
| Django-Bolt, statements prepared in PostgreSQL | 2,136 | 1,749 to 2,663 | 0.72x | 24.98 ms | 159.45 ms | 531 µs |
| quickset, plan tier, statements prepared in PostgreSQL | 5,801 | 5,681 to 5,968 | 1.96x | 9.94 ms | 26.88 ms | 220 µs |
<!-- prepared:end -->

The two Django-Bolt variants were measured a second time, some minutes later
(2026-12-03 16:15 UTC, `bench/results/prepared-check.json`), because the first run
has Django-Bolt slower with prepared statements on one row. Requests per second:

| Route | Run | Django-Bolt | Django-Bolt, statements prepared |
| --- | --- | ---: | ---: |
| 10 rows | first | 2,405 | 2,588 |
| 10 rows | second | 2,914 | 2,789 |
| 100 rows | first | 1,655 | 1,648 |
| 100 rows | second | 1,816 | 1,958 |
| 1 row | first | 2,959 | 2,136 |
| 1 row | second | 2,991 | 3,419 |

The difference changes its sign between the two runs, on two of the three
routes. For Django-Bolt, and for the plan tier on it, this machine cannot show
what a prepared statement changes. The second run is
`scripts/bench released --output prepared-check --variants bolt,bolt-prepared`,
which was on django-bolt 0.13.0 then.

## Where the time of one request goes

`make bench-stages` (`bench/stages.py`) times each stage of the 10-row read on
its own, in one process, with no HTTP and no server, on the benchmark's
database: what Django-Bolt does with the QuerySet that a handler returns, and
what the plan tier does instead. The two paths alternate from round to round
after a warm-up of both. CPU is the time of the process, so it leaves out the
wait for PostgreSQL.

<!-- stages:start -->
| Condition | Value |
| --- | --- |
| date | 2026-12-09 16:36 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| msgspec | 0.23.0 |
| database | PostgreSQL in a second container, 2000 articles, the 10-row query of the benchmark |
| method | one process, no HTTP; each stage 2000 times a round, 9 rounds, the order of the two paths alternating; the median round. Elapsed time, and the CPU time of the process, which leaves out the wait for PostgreSQL |
| converters | none |

Microseconds for one read, the median round. CPU leaves out the wait for PostgreSQL.

| Stage | Django-Bolt, elapsed | Django-Bolt, CPU | Plan tier, elapsed | Plan tier, CPU |
| --- | ---: | ---: | ---: | ---: |
| build the QuerySet | 62.5 | 62.5 | — | — |
| compile it to SQL | 64.4 | 64.4 | — | — |
| bind the value | — | — | 0.2 | 0.2 |
| run it and fetch the rows | 124.6 | 52.5 | 123.0 | 53.1 |
| rows to dicts | 3.2 | 3.2 | 4.7 | 4.7 |
| validate (msgspec.convert) | 2.1 | 2.1 | 2.2 | 2.2 |
| encode JSON | 1.9 | 1.9 | 1.9 | 1.9 |
| **sum of the stages** | **258.8** | **186.7** | **132.0** | **62.1** |
| end to end, timed as one | 315.4 | 242.6 | 136.0 | 64.4 |
<!-- stages:end -->

- **The plan tier removes building and compiling the QuerySet**:
  62 µs and 64 µs of CPU here. It also removes
  Django's evaluation of the QuerySet around them: the ORM path end to end
  takes 56 µs more than its stages add up to, for iterating, the
  chunked fetch and the pipeline of converters. One read costs
  243 µs of CPU on the ORM path and 64 µs on the plan tier.
- **Running the query and fetching the rows costs the same on both**: about
  53 µs of CPU, and about 123 µs elapsed with the wait for PostgreSQL.
- **Rows to dicts, validation and JSON are small for 10 rows**: under 10 µs
  together.
- The server's saving on the same laptop (about 160 to 210 µs a request, see
  the next section) is of the same size. HTTP and Django-Bolt's own work are not in these stages, and
  the two paths share them.

## The spread across fresh processes

`make bench-spread` (`bench/spread.py`) starts a new server process for each
variant five times, alternating which variant goes first, and measures the
10-row route five times in each process, as `make bench` does.

<!-- spread:start -->
| Condition | Value |
| --- | --- |
| date | 2026-12-09 16:44 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| django-bolt | 0.13.0 (the release on PyPI) |
| msgspec | 0.23.0 |
| psycopg | 3.3.9 |
| server | 1 process for each variant, on CPUs 0-3; Django-Bolt with runbolt |
| database | PostgreSQL 17 in a second container, on its own CPUs (compose.bench.yaml), 2000 articles |
| load | wrk in the server's container, on CPUs 4-5, 2 threads, 64 connections; in each of 5 fresh processes for each variant, a 2 s warm-up and 5 runs of 8 s |
| access log | off for every variant |

`GET /list?min_score=10`, the 10-row route. Lowest, median and highest.

| Figure | Across | Django-Bolt | Plan tier |
| --- | --- | ---: | ---: |
| Server CPU per request | the processes (median of each) | 397 / **404** / 452 µs | 236 / **240** / 256 µs |
| Server CPU per request | every run | 390 / **404** / 496 µs | 235 / **240** / 372 µs |
| Requests per second | the processes (median of each) | 2,529 / **2,834** / 2,894 | 4,940 / **5,212** / 5,259 |
| Requests per second | every run | 2,306 / **2,834** / 2,943 | 3,404 / **5,209** / 5,289 |

The saving in CPU for a request, process by process: 161 to 208 µs, median 164 µs.
<!-- spread:end -->

- **The saving held in every process**: 161 to 208 µs of CPU a request,
  median 164 µs.
- Within a process, the five runs of a variant stayed within a few percent,
  except in two processes in which the laptop was busier (a macOS storage scan
  used about two cores during the run). Their slowest runs are the far ends of
  "every run".

## Latency at a fixed rate

`make bench-latency` (`bench/latency.py`) sends the 10-row route at a fixed
rate with oha, which corrects for coordinated omission, and reports p50, p95
and p99 at each rate. `make bench` keeps 64 connections busy and lets the rate
vary: that shows how much one process can answer, not the latency below that.

<!-- latency:start -->
| Condition | Value |
| --- | --- |
| date | 2026-12-09 16:51 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| django-bolt | 0.13.0 (the release on PyPI) |
| msgspec | 0.23.0 |
| psycopg | 3.3.9 |
| server | 1 process for each variant, on CPUs 0-3; Django-Bolt with runbolt |
| database | PostgreSQL 17 in a second container, on its own CPUs (compose.bench.yaml), 2000 articles |
| load | oha 1.17.0 in the server's container, on CPUs 4-5, 64 connections, a fixed rate with latency correction; for each rate a 5 s warm-up and 30 s measured |
| access log | off for every variant |

`GET /list?min_score=10`, the 10-row route.

| Rate asked | Variant | Rate reached | p50 | p95 | p99 | Server CPU per request |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1,000 | Django-Bolt | 1,000 | 0.85 ms | 1.51 ms | 3.24 ms | 547 µs |
| 1,000 | quickset, plan tier | 1,000 | 0.75 ms | 1.77 ms | 3.92 ms | 454 µs |
| 2,000 | Django-Bolt | 2,000 | 1.63 ms | 3.79 ms | 37.98 ms | 458 µs |
| 2,000 | quickset, plan tier | 2,000 | 0.92 ms | 3.14 ms | 53.82 ms | 338 µs |
| 2,500 | Django-Bolt | 2,251 | 1946.92 ms | 3032.30 ms | 3093.31 ms | 529 µs |
| 2,500 | quickset, plan tier | 2,500 | 1.12 ms | 24.25 ms | 130.72 ms | 302 µs |
<!-- latency:end -->

- **At 1,000 requests a second both are far below their limit, and the
  latency is about the same.** A first run of the same script had the plan
  tier slightly ahead at p95 (1.86 against 1.97 ms), this one Django-Bolt.
  Below saturation, the saving in CPU is spare CPU, not a shorter wait.
- **The difference is near the limit of one process.** At 2,500 requests a
  second, Django-Bolt could not keep up in this run (it reached 2,251, and the
  requests queued), and the plan tier held the rate. In the first run both
  held 2,500, Django-Bolt with a p95 of 25 ms and the plan tier with 1.8 ms.
  Near saturation, the figures change from run to run on this laptop.
- The server CPU for a request is higher at a low rate than in `make bench`,
  for both: an idle server spends CPU between requests too.

## What the numbers say

On django-bolt 0.14.0, on GitHub's machines (the tables under "Results"):

- **The plan tier on a thread** answered 2.3 times the requests of plain
  Django-Bolt on the 10-row route. A request cost about half the CPU: 456 µs
  against 954 µs.
- **The plan tier on the event loop** answered 4.5 to 4.8 times the requests,
  for 181 µs. Django-Bolt alone with the same setting answered 1.2 to 1.3
  times, for 663 µs.
- **The native tier** answered 7.2 to 7.5 times the requests, for 115 µs. That
  is less than the 19 times of the laptop. Here its server used about one of
  its two CPUs (8,784 requests a second at 115 µs each), so the CPU of the
  server was not the limit. PostgreSQL and wrk had one CPU each, and the
  executor has two threads and eight connections. Which of them was the limit
  was not measured.
- **Django alone**, with one gunicorn worker, answered 0.6 times the requests
  of Django-Bolt, for a little more CPU: 1,099 µs against 954 µs.

On the laptop, from 2 to 9 December (every other table):

<!-- reading:start -->
- **The plan tier on a thread** answers 1.8 times the requests of plain
  Django-Bolt on the 10-row route, 1.4 times on 100 rows and 1.8 times on one row. The
  saving is the SQL that Django no longer builds: about 154 µs of CPU for a
  request on the 10-row route.
- **On django-bolt 0.13.0**, the same path answers
  2.0 times the requests on the 10-row route,
  1.6 times on 100 rows and 1.8 times on one row. This was
  what `pip install django-quickset` gave before Django-Bolt 0.14.0, with no
  other change.
- **The plan tier on the event loop** answers 5.0 times the requests on the
  10-row route and 7.2 times on one row. It is 3.5 times Django-Bolt's own
  event-loop reads on the 10-row route, so the two changes add up: no thread
  waits for the database, and no SQL is built.
- **The plan tier on the event loop gets most of the saving in CPU**: a
  request costs 68 µs on the 10-row route, where plain Django-Bolt uses 391 µs
  and the native tier 42 µs. On one row it is 42 µs against 34 µs. It keeps
  authentication, guards, the access log and OpenAPI. That makes it the tier
  to recommend where Django-Bolt has event-loop reads.
- **The native tier** answers 19 times the requests on the 10-row route and 20
  times on one row. Much of its lead over the plan tier on the event loop is
  that it is not bound by the GIL: one process uses several cores. Its CPU for
  a request is lower too, but by less than the requests per second suggest:
  42 µs against 68 µs on the 10-row route, and 34 µs against 42 µs on one row.
- **Django-Bolt against Django alone.** On one process, Django-Bolt 0.13.0
  answers 1.5 times the requests of Django's best setup on the 10-row route
  (2,743 against 1,875), 1.3 times on 100 rows and 1.3 times on one row. The CPU for
  a request is about the same: 419 µs against 445 µs on the 10-row route,
  595 against 558 on 100 rows, 341 against 336 on one row. The work of these routes is
  in the ORM, and Django-Bolt does that work as Django does. What it adds here
  is that requests overlap while they wait for the database.
- **The plan tier against Django alone.** With django-bolt 0.13.0, the
  plan tier answered 5,499 requests a second on the 10-row route. That is
  2.9 times Django alone, from two runs of the same day in which Django-Bolt
  answered 2,745 and 2,743. A request costs 226 µs of CPU, where Django alone
  uses 445 µs.
- **The fastest tiers against Django alone** are on another build of
  Django-Bolt (its master branch) and from another run, so these ratios are
  rougher: the plan tier with event-loop reads answers about 8 times the
  requests of Django alone on the 10-row route, and the native tier about 30
  times. In CPU for a request it is 68 µs and 42 µs against 445 µs.
- **One process is not a deployment.** Django alone scales by adding worker
  processes, and so does Django-Bolt. These tables say what one process does
  and what a request costs. Where every CPU is busy, the CPU for a request
  decides how much a machine can serve.
- **Django's async views cost the most here:** 1,096 µs of CPU for a request on
  the 10-row route, 2.5 times the sync view. Each query crosses from the event
  loop to a thread and back.
- **With 100 rows, the rows are the work.** Every Python variant spends its
  time turning 100 rows into Python objects and then into JSON, so the plan
  tier gains less there (2.1 times on the event loop). The native tier
  writes the JSON from the bytes that PostgreSQL sent, and gains 12 times.
- **A prepared statement saves little here, because the work is not in
  PostgreSQL.** These figures are from `make bench-prepared`, a run of its own
  on a busier machine, so compare them with each other only. With prepared
  statements on, Django alone answered 1.14 times the requests on the 10-row
  route (2,206 against 1,927), 1.08 times on 100 rows and 1.09 times on one
  row. PostgreSQL plans the 10-row statement in about 14 µs
  (`EXPLAIN ANALYZE`). Django spends about 200 µs of CPU in the ORM for the
  same request, and it does so before a prepared statement is sent.
- **Under Django-Bolt and the plan tier, the effect of a prepared statement is
  inside the noise of this machine.** The first run has Django-Bolt at 1.08
  times on the 10-row route and 0.72 times on one row, and the second run has
  0.96 times and 1.14 times. The plan tier was at 1.07 times on the 10-row
  route (5,129 against 4,812), 0.99 times on 100 rows and 0.96 times on one
  row. Nothing here says that the two add up, and nothing says that they do
  not. The native tier prepares each statement on its own connections already.
- **Fixing the SQL once is the large saving, on plain Django too.** A plain
  Django view that does no ORM work for a request answered 1.66 times the
  requests of the ORM view on the 10-row route (3,204 against 1,927), for
  228 µs of CPU where the ORM view uses 435 µs. That is the saving of the plan
  tier, on another server. An extension that prepares a QuerySet once gives
  plain Django this saving, for the QuerySets it can handle. Preparing the
  fixed statement in PostgreSQL added 1.03 times.
- **What the plan tier adds to a fixed statement is the checking, not the
  speed.** It finds where each value is bound from an ordinary QuerySet, keeps
  one statement for each range of values where Django writes other SQL, and
  refuses a route that it cannot prove. The views with fixed SQL in this
  benchmark are wrong for a `min_score` outside the range of `integer`.
- **For prepared statements, read requests per second first.** The CPU of
  PostgreSQL is not in the column "Server CPU per request", and part of what a
  prepared statement saves is there.
- No response was other than 2xx, and wrk reported no socket error, in any run.
  An earlier run of an older version of the script, without CPU pinning,
  counted 4 errors in about a million requests on one native route. That
  version did not tell a bad response from a socket error, so the kind is
  unknown. They did not appear again.
<!-- reading:end -->
