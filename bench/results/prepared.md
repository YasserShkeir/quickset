# Benchmark results

Written by `bench/run.py`. Do not edit by hand.

| Condition | Value |
| --- | --- |
| date | 2026-12-03 16:09 UTC |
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
| prepared statements | only where a variant says so: `server_side_binding` and `prepare_threshold = 0` in Django's database OPTIONS, so psycopg prepares each statement once for a connection. Django's default, in every other variant, is to bind on the client and to prepare nothing |

## 10 rows, filtered and ordered

`GET /list?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 1,927 | 1,658 to 2,069 | 0.80x | 30.89 ms | 92.89 ms | 435 µs |
| Django alone, statements prepared in PostgreSQL | 2,206 | 2,166 to 2,208 | 0.92x | 28.42 ms | 33.84 ms | 401 µs |
| Django alone, SQL fixed once (no ORM for a request) | 3,204 | 2,651 to 3,421 | 1.33x | 18.68 ms | 75.61 ms | 228 µs |
| Django alone, SQL fixed once and prepared in PostgreSQL | 3,313 | 3,200 to 3,495 | 1.38x | 17.24 ms | 84.13 ms | 244 µs |
| Django-Bolt | 2,405 | 2,253 to 2,595 | 1.00x | 24.57 ms | 73.53 ms | 474 µs |
| quickset, plan tier | 4,812 | 4,074 to 5,289 | 2.00x | 11.44 ms | 28.90 ms | 261 µs |
| Django-Bolt, statements prepared in PostgreSQL | 2,588 | 2,418 to 2,753 | 1.08x | 23.39 ms | 60.46 ms | 440 µs |
| quickset, plan tier, statements prepared in PostgreSQL | 5,129 | 4,964 to 5,210 | 2.13x | 11.27 ms | 29.59 ms | 244 µs |

## 100 rows

`GET /page?min_score=10`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 1,383 | 1,083 to 1,454 | 0.84x | 43.68 ms | 92.55 ms | 608 µs |
| Django alone, statements prepared in PostgreSQL | 1,493 | 1,484 to 1,519 | 0.90x | 41.60 ms | 53.66 ms | 574 µs |
| Django alone, SQL fixed once (no ORM for a request) | 1,855 | 1,750 to 2,061 | 1.12x | 31.17 ms | 314.62 ms | 413 µs |
| Django alone, SQL fixed once and prepared in PostgreSQL | 1,774 | 1,680 to 2,009 | 1.07x | 31.81 ms | 158.40 ms | 447 µs |
| Django-Bolt | 1,655 | 1,588 to 1,708 | 1.00x | 35.66 ms | 80.96 ms | 705 µs |
| quickset, plan tier | 2,482 | 1,742 to 2,759 | 1.50x | 21.98 ms | 85.07 ms | 507 µs |
| Django-Bolt, statements prepared in PostgreSQL | 1,648 | 1,556 to 1,736 | 1.00x | 35.65 ms | 99.73 ms | 703 µs |
| quickset, plan tier, statements prepared in PostgreSQL | 2,469 | 2,141 to 2,636 | 1.49x | 22.63 ms | 58.48 ms | 508 µs |

## 1 row by primary key

`GET /detail/1234`

| Variant | Requests/s | Slowest to fastest run | vs Django-Bolt | p50 | p99 | Server CPU per request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django alone, gunicorn, 1 sync worker | 2,223 | 1,756 to 2,365 | 0.75x | 26.17 ms | 84.28 ms | 376 µs |
| Django alone, statements prepared in PostgreSQL | 2,425 | 1,896 to 2,540 | 0.82x | 24.19 ms | 134.59 ms | 364 µs |
| Django alone, SQL fixed once (no ORM for a request) | 3,702 | 3,248 to 3,943 | 1.25x | 15.55 ms | 211.53 ms | 207 µs |
| Django alone, SQL fixed once and prepared in PostgreSQL | 4,275 | 3,066 to 4,314 | 1.45x | 14.64 ms | 27.26 ms | 191 µs |
| Django-Bolt | 2,959 | 2,722 to 2,967 | 1.00x | 20.48 ms | 59.64 ms | 391 µs |
| quickset, plan tier | 6,057 | 4,899 to 6,214 | 2.05x | 9.71 ms | 20.40 ms | 210 µs |
| Django-Bolt, statements prepared in PostgreSQL | 2,136 | 1,749 to 2,663 | 0.72x | 24.98 ms | 159.45 ms | 531 µs |
| quickset, plan tier, statements prepared in PostgreSQL | 5,801 | 5,681 to 5,968 | 1.96x | 9.94 ms | 26.88 ms | 220 µs |
