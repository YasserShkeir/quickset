# The spread across fresh processes

Written by `bench/spread.py`. Do not edit by hand.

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
