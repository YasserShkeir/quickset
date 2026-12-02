# Benchmark results

Written by `bench/run.py`. Do not edit by hand.

| Condition | Value |
| --- | --- |
| date | 2026-12-02 17:29 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| django-bolt | 0.13.0 at f42ed9e45250 (master) |
| msgspec | 0.23.0 |
| psycopg | 3.3.9 |
| server | runbolt, 1 process; native executor with 2 threads and 8 connections |
| database | PostgreSQL in a second container, 2000 articles |
| load | wrk in the server's container, 2 threads, 64 connections, 8 s for each run, median of 3 runs |
| access log | off for every variant |

## 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 1,680 | 1.00x | 32.96 ms | 210.23 ms | 679 µs |
| quickset, plan tier | 2,877 | 1.71x | 17.64 ms | 167.82 ms | 437 µs |
| quickset, native tier | 33,017 | 19.65x | 1.55 ms | 24.42 ms | 60 µs |
| Django-Bolt, BOLT_ASYNC_ORM_ON_LOOP | 3,691 | 2.20x | 16.03 ms | 35.63 ms | 271 µs |

## 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 1,317 | 1.00x | 45.23 ms | 179.52 ms | 904 µs |
| quickset, plan tier | 2,203 | 1.67x | 23.96 ms | 268.31 ms | 588 µs |
| quickset, native tier | 16,955 | 12.87x | 3.32 ms | 20.51 ms | 130 µs |
| Django-Bolt, BOLT_ASYNC_ORM_ON_LOOP | 2,182 | 1.66x | 28.15 ms | 142.02 ms | 458 µs |

## 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: |
| Django-Bolt | 2,198 | 1.00x | 24.14 ms | 226.93 ms | 527 µs |
| quickset, plan tier | 4,325 | 1.97x | 11.73 ms | 50.22 ms | 293 µs |
| quickset, native tier | 55,374 | 25.19x | 1.00 ms | 25.13 ms | 38 µs |
| Django-Bolt, BOLT_ASYNC_ORM_ON_LOOP | 5,790 | 2.63x | 10.63 ms | 16.83 ms | 173 µs |
