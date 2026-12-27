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
| Django alone, gunicorn, 1 sync worker | 737 | 736 to 744 | 0.62x | 85.42 ms | 94.85 ms | 1,156 µs |
| Django-Bolt | 1,188 | 1,181 to 1,197 | 1.00x | 50.92 ms | 95.29 ms | 976 µs |
| quickset, plan tier | 2,709 | 2,667 to 2,735 | 2.28x | 22.16 ms | 40.38 ms | 473 µs |
| quickset, native tier | 8,869 | 8,766 to 8,936 | 7.46x | 7.05 ms | 9.91 ms | 116 µs |
| Django-Bolt, reads on its event loop | 1,538 | 1,518 to 1,540 | 1.29x | 41.25 ms | 55.71 ms | 652 µs |
| quickset, plan tier, reads on the event loop | 5,642 | 5,594 to 5,667 | 4.75x | 11.03 ms | 17.87 ms | 177 µs |

## 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 575 | 573 to 577 | 0.69x | 109.60 ms | 126.16 ms | 1,497 µs |
| Django-Bolt | 835 | 828 to 841 | 1.00x | 69.53 ms | 118.82 ms | 1,362 µs |
| quickset, plan tier | 1,428 | 1,421 to 1,434 | 1.71x | 41.51 ms | 73.04 ms | 856 µs |
| quickset, native tier | 3,157 | 3,136 to 3,170 | 3.78x | 19.89 ms | 25.27 ms | 207 µs |
| Django-Bolt, reads on its event loop | 961 | 955 to 966 | 1.15x | 66.22 ms | 77.90 ms | 1,041 µs |
| quickset, plan tier, reads on the event loop | 1,904 | 1,896 to 1,910 | 2.28x | 33.30 ms | 39.03 ms | 525 µs |

## 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 855 | 849 to 862 | 0.64x | 73.20 ms | 101.22 ms | 1,006 µs |
| Django-Bolt | 1,341 | 1,332 to 1,362 | 1.00x | 45.22 ms | 85.86 ms | 886 µs |
| quickset, plan tier | 3,303 | 3,289 to 3,316 | 2.46x | 18.23 ms | 31.40 ms | 397 µs |
| quickset, native tier | 9,603 | 9,591 to 9,613 | 7.16x | 6.53 ms | 8.98 ms | 106 µs |
| Django-Bolt, reads on its event loop | 2,176 | 2,174 to 2,185 | 1.62x | 28.83 ms | 39.38 ms | 460 µs |
| quickset, plan tier, reads on the event loop | 7,222 | 7,182 to 7,261 | 5.38x | 8.91 ms | 14.07 ms | 139 µs |
