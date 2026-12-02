# Benchmark results

Written by `bench/run.py`. Do not edit by hand.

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

## 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 2,745 | 2,632 to 2,858 | 1.00x | 22.50 ms | 40.46 ms | 416 µs |
| quickset, plan tier | 5,499 | 5,430 to 5,520 | 2.00x | 10.88 ms | 21.53 ms | 226 µs |

## 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 1,790 | 1,476 to 1,927 | 1.00x | 32.96 ms | 71.76 ms | 654 µs |
| quickset, plan tier | 2,888 | 2,855 to 2,894 | 1.61x | 20.45 ms | 38.20 ms | 430 µs |

## 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 3,470 | 3,451 to 3,480 | 1.00x | 18.09 ms | 31.92 ms | 333 µs |
| quickset, plan tier | 6,154 | 5,956 to 6,235 | 1.77x | 9.65 ms | 19.56 ms | 206 µs |
