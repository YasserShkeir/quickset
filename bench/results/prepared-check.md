# Benchmark results

Written by `bench/run.py`. Do not edit by hand.

| Condition | Value |
| --- | --- |
| date | 2026-12-03 16:15 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| django-bolt | 0.13.0 (the release on PyPI) |
| msgspec | 0.23.0 |
| psycopg | 3.3.9 |
| server | 1 process for each variant, on CPUs 0-3; Django-Bolt with runbolt |
| database | PostgreSQL 17 in a second container, on its own CPUs (compose.bench.yaml), 2000 articles |
| load | wrk in the server's container, on CPUs 4-5, 2 threads, 64 connections, 8 s for each run, median of 5 runs |
| access log | off for every variant |
| prepared statements | only where a variant says so: `server_side_binding` and `prepare_threshold = 0` in Django's database OPTIONS, so psycopg prepares each statement once for a connection. Django's default, in every other variant, is to bind on the client and to prepare nothing |

## 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 2,914 | 2,240 to 2,957 | 1.00x | 21.24 ms | 45.08 ms | 389 µs |
| Django-Bolt, statements prepared in PostgreSQL | 2,789 | 2,577 to 2,838 | 0.96x | 21.83 ms | 66.96 ms | 407 µs |

## 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 1,816 | 1,601 to 1,892 | 1.00x | 32.78 ms | 108.60 ms | 642 µs |
| Django-Bolt, statements prepared in PostgreSQL | 1,958 | 1,914 to 1,987 | 1.08x | 31.38 ms | 53.37 ms | 595 µs |

## 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 2,991 | 1,980 to 3,440 | 1.00x | 20.46 ms | 40.70 ms | 385 µs |
| Django-Bolt, statements prepared in PostgreSQL | 3,419 | 3,381 to 3,469 | 1.14x | 18.35 ms | 30.65 ms | 337 µs |
