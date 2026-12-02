# Benchmarks

`make bench` runs `bench/run.py` in the dev container. It writes
`bench/results/latest.json` and `bench/results/latest.md`. Then `make figures`
draws the charts (`bench/chart.py`) and the diagrams of the README
(`bench/diagrams.py`) in `docs/assets/`. Every figure in them comes from the
JSON file. The tables under "Results" are a copy of `latest.md`.

`make bench-released` runs the same script on the django-bolt that PyPI has.
That Django-Bolt has no native routes and no event-loop reads, so two variants
run: plain Django-Bolt, and the plan tier on a thread. It writes
`bench/results/released.json` and `released.md`.

`make bench-django` measures Django alone, with no Django-Bolt, next to the
django-bolt that PyPI has: the same three queries as plain Django views
(`bench/plain_django.py`), on gunicorn and on uvicorn. It writes
`bench/results/django.json` and `django.md`.

## What is compared

Each workload is one query with one response, served five ways by the same server:

| Variant | What serves the route |
| --- | --- |
| Django-Bolt | A plain handler that returns the QuerySet, as the Django-Bolt documentation writes it. |
| Django-Bolt, reads on its event loop | The same, with `BOLT_ASYNC_ORM_ON_LOOP = True`: Rust sends the query, so no thread waits for the database. Master branch only. |
| quickset, plan tier | The recorded statement, on Django's connection, on a thread. |
| quickset, plan tier, reads on the event loop | The recorded statement, sent through the same event-loop path. |
| quickset, native tier | The recorded statement, from the Rust executor. No Python runs for the request. |

Before it measures anything, the script requests each workload from every
variant and stops unless the bodies are byte for byte the same.

## How to read the numbers

- **They are from one laptop.** The server, the load generator and PostgreSQL
  share one Docker Desktop virtual machine on an Apple-silicon MacBook. The
  numbers compare the variants with each other. They say nothing about another
  machine, and they are not production measurements.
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
- **The CPUs are pinned**: the server on four, the load generator on two,
  PostgreSQL on five others. Without pinning, the same script gave lower
  figures for every variant and a wider spread, because the three compete. The
  column "Slowest to fastest run" shows the spread of the five runs. Pinning
  needs 11 CPUs in Docker. With fewer, `make bench` runs without it and says
  so in its report.

## Results

<!-- results:start -->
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

## 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 2,915 | 2,868 to 2,950 | 1.00x | 21.50 ms | 33.34 ms | 391 µs |
| quickset, plan tier | 5,281 | 5,018 to 5,292 | 1.81x | 11.16 ms | 23.02 ms | 237 µs |
| quickset, native tier | 55,601 | 51,849 to 57,386 | 19.08x | 1.09 ms | 3.84 ms | 42 µs |
| Django-Bolt, reads on its event loop | 4,209 | 4,186 to 4,273 | 1.44x | 14.73 ms | 19.60 ms | 238 µs |
| quickset, plan tier, reads on the event loop | 14,713 | 11,798 to 15,502 | 5.05x | 3.97 ms | 12.27 ms | 68 µs |

## 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 1,913 | 1,849 to 2,006 | 1.00x | 31.83 ms | 50.64 ms | 611 µs |
| quickset, plan tier | 2,703 | 1,856 to 2,810 | 1.41x | 21.79 ms | 41.82 ms | 465 µs |
| quickset, native tier | 23,816 | 22,927 to 24,828 | 12.45x | 2.59 ms | 4.65 ms | 106 µs |
| Django-Bolt, reads on its event loop | 2,369 | 2,276 to 2,465 | 1.24x | 27.06 ms | 40.11 ms | 423 µs |
| quickset, plan tier, reads on the event loop | 3,934 | 3,841 to 4,003 | 2.06x | 15.81 ms | 28.30 ms | 254 µs |

## 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 3,307 | 3,240 to 3,400 | 1.00x | 18.87 ms | 30.61 ms | 349 µs |
| quickset, plan tier | 6,072 | 5,868 to 6,134 | 1.84x | 9.77 ms | 19.33 ms | 211 µs |
| quickset, native tier | 67,004 | 62,226 to 68,425 | 20.26x | 0.91 ms | 3.47 ms | 34 µs |
| Django-Bolt, reads on its event loop | 5,564 | 5,103 to 5,883 | 1.68x | 10.85 ms | 24.80 ms | 180 µs |
| quickset, plan tier, reads on the event loop | 23,689 | 23,298 to 24,277 | 7.16x | 2.53 ms | 4.72 ms | 42 µs |
<!-- results:end -->

## On the released Django-Bolt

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

## What the numbers say

<!-- reading:start -->
- **The plan tier on a thread** answers 1.8 times the requests of plain
  Django-Bolt on the 10-row route, 1.4 times on 100 rows and 1.8 times on one row. The
  saving is the SQL that Django no longer builds: about 154 µs of CPU for a
  request on the 10-row route.
- **On the released django-bolt 0.13.0**, the same path answers
  2.0 times the requests on the 10-row route,
  1.6 times on 100 rows and 1.8 times on one row. This is
  what `pip install django-quickset` gives today, with no other change.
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
- **The plan tier against Django alone.** With the Django-Bolt from PyPI, the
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
- No response was other than 2xx, and wrk reported no socket error, in any run.
  An earlier run of an older version of the script, without CPU pinning,
  counted 4 errors in about a million requests on one native route. That
  version did not tell a bad response from a socket error, so the kind is
  unknown. They did not appear again.
<!-- reading:end -->
