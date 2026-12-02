# Benchmark results

Written by `bench/run.py`. Do not edit by hand.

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

## 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 1,875 | 1,666 to 1,978 | 0.68x | 31.05 ms | 88.64 ms | 445 µs |
| Django alone, gunicorn, 1 worker with 8 threads | 1,856 | 1,643 to 1,879 | 0.68x | 33.89 ms | 44.37 ms | 651 µs |
| Django alone, uvicorn, async views | 1,020 | 1,019 to 1,024 | 0.37x | 61.42 ms | 83.83 ms | 1,096 µs |
| Django-Bolt | 2,743 | 2,694 to 2,841 | 1.00x | 22.49 ms | 46.89 ms | 419 µs |

## 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 1,513 | 1,468 to 1,524 | 0.77x | 41.48 ms | 58.64 ms | 558 µs |
| Django alone, gunicorn, 1 worker with 8 threads | 1,344 | 1,315 to 1,359 | 0.69x | 45.96 ms | 80.18 ms | 908 µs |
| Django alone, uvicorn, async views | 671 | 646 to 852 | 0.34x | 85.68 ms | 213.50 ms | 1,689 µs |
| Django-Bolt | 1,960 | 1,879 to 1,995 | 1.00x | 31.45 ms | 55.90 ms | 595 µs |

## 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 2,513 | 2,487 to 2,534 | 0.74x | 25.00 ms | 33.57 ms | 336 µs |
| Django alone, gunicorn, 1 worker with 8 threads | 2,137 | 2,102 to 2,148 | 0.63x | 29.54 ms | 36.07 ms | 577 µs |
| Django alone, uvicorn, async views | 948 | 783 to 970 | 0.28x | 60.81 ms | 257.77 ms | 1,183 µs |
| Django-Bolt | 3,387 | 3,364 to 3,410 | 1.00x | 18.43 ms | 34.87 ms | 341 µs |
