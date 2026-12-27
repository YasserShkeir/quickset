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
| Django alone, gunicorn, 1 sync worker | 772 | 770 to 776 | 0.63x | 81.10 ms | 92.94 ms | 1,099 µs |
| Django-Bolt | 1,223 | 1,216 to 1,237 | 1.00x | 49.43 ms | 89.49 ms | 954 µs |
| quickset, plan tier | 2,834 | 2,803 to 2,903 | 2.32x | 21.22 ms | 38.91 ms | 456 µs |
| quickset, native tier | 8,784 | 8,760 to 8,839 | 7.18x | 7.09 ms | 10.23 ms | 115 µs |
| Django-Bolt, reads on its event loop | 1,508 | 1,503 to 1,642 | 1.23x | 41.95 ms | 58.25 ms | 663 µs |
| quickset, plan tier, reads on the event loop | 5,541 | 5,526 to 5,566 | 4.53x | 11.37 ms | 20.43 ms | 181 µs |

## 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 593 | 582 to 594 | 0.68x | 105.71 ms | 117.38 ms | 1,441 µs |
| Django-Bolt | 866 | 860 to 878 | 1.00x | 66.88 ms | 112.20 ms | 1,312 µs |
| quickset, plan tier | 1,431 | 1,421 to 1,448 | 1.65x | 41.48 ms | 74.74 ms | 861 µs |
| quickset, native tier | 3,142 | 3,140 to 3,147 | 3.63x | 19.87 ms | 25.95 ms | 205 µs |
| Django-Bolt, reads on its event loop | 950 | 944 to 959 | 1.10x | 67.31 ms | 79.81 ms | 1,052 µs |
| quickset, plan tier, reads on the event loop | 1,862 | 1,854 to 1,875 | 2.15x | 34.06 ms | 41.93 ms | 537 µs |

## 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 900 | 894 to 904 | 0.63x | 69.78 ms | 80.65 ms | 951 µs |
| Django-Bolt | 1,423 | 1,417 to 1,455 | 1.00x | 42.72 ms | 79.53 ms | 837 µs |
| quickset, plan tier | 3,436 | 3,425 to 3,460 | 2.41x | 17.54 ms | 32.27 ms | 388 µs |
| quickset, native tier | 9,171 | 9,122 to 9,205 | 6.44x | 6.83 ms | 9.82 ms | 94 µs |
| Django-Bolt, reads on its event loop | 2,202 | 2,175 to 2,222 | 1.55x | 28.50 ms | 39.30 ms | 455 µs |
| quickset, plan tier, reads on the event loop | 7,304 | 7,168 to 7,316 | 5.13x | 8.66 ms | 15.01 ms | 137 µs |
