# Benchmark results

Written by `bench/run.py`. Do not edit by hand.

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

## 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 760 | 760 to 774 | 0.63x | 82.66 ms | 95.12 ms | 1,118 µs |
| Django-Bolt | 1,208 | 1,189 to 1,234 | 1.00x | 50.24 ms | 88.67 ms | 963 µs |
| quickset, plan tier | 2,799 | 2,766 to 2,817 | 2.32x | 21.52 ms | 38.94 ms | 460 µs |
| quickset, native tier | 8,705 | 8,662 to 8,742 | 7.21x | 7.16 ms | 10.36 ms | 121 µs |
| Django-Bolt, reads on its event loop | 1,502 | 1,487 to 1,517 | 1.24x | 42.54 ms | 55.69 ms | 666 µs |
| quickset, plan tier, reads on the event loop | 5,767 | 5,730 to 5,791 | 4.78x | 10.86 ms | 20.69 ms | 173 µs |

## 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 588 | 585 to 596 | 0.67x | 107.16 ms | 118.63 ms | 1,459 µs |
| Django-Bolt | 873 | 852 to 881 | 1.00x | 65.61 ms | 121.19 ms | 1,299 µs |
| quickset, plan tier | 1,399 | 1,396 to 1,402 | 1.60x | 42.82 ms | 78.13 ms | 880 µs |
| quickset, native tier | 3,122 | 3,111 to 3,131 | 3.57x | 20.04 ms | 25.98 ms | 211 µs |
| Django-Bolt, reads on its event loop | 959 | 958 to 982 | 1.10x | 66.63 ms | 71.43 ms | 1,044 µs |
| quickset, plan tier, reads on the event loop | 1,933 | 1,931 to 1,965 | 2.21x | 32.81 ms | 36.27 ms | 517 µs |

## 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 891 | 870 to 893 | 0.63x | 71.07 ms | 79.00 ms | 961 µs |
| Django-Bolt | 1,423 | 1,391 to 1,433 | 1.00x | 42.77 ms | 78.28 ms | 835 µs |
| quickset, plan tier | 3,306 | 3,224 to 3,322 | 2.32x | 18.24 ms | 33.42 ms | 404 µs |
| quickset, native tier | 9,291 | 9,222 to 9,336 | 6.53x | 6.72 ms | 9.61 ms | 110 µs |
| Django-Bolt, reads on its event loop | 2,238 | 2,227 to 2,246 | 1.57x | 28.02 ms | 38.59 ms | 447 µs |
| quickset, plan tier, reads on the event loop | 7,478 | 7,275 to 7,542 | 5.26x | 8.39 ms | 15.17 ms | 134 µs |
