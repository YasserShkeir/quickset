# Benchmark results

Written by `bench/run.py`. Do not edit by hand.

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
