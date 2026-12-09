# Latency at a fixed rate

Written by `bench/latency.py`. Do not edit by hand.

| Condition | Value |
| --- | --- |
| date | 2026-12-09 16:51 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| django-bolt | 0.13.0 (the release on PyPI) |
| msgspec | 0.23.0 |
| psycopg | 3.3.9 |
| server | 1 process for each variant, on CPUs 0-3; Django-Bolt with runbolt |
| database | PostgreSQL 17 in a second container, on its own CPUs (compose.bench.yaml), 2000 articles |
| load | oha 1.17.0 in the server's container, on CPUs 4-5, 64 connections, a fixed rate with latency correction; for each rate a 5 s warm-up and 30 s measured |
| access log | off for every variant |

`GET /list?min_score=10`, the 10-row route.

| Rate asked | Variant | Rate reached | p50 | p95 | p99 | Server CPU per request |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1,000 | Django-Bolt | 1,000 | 0.85 ms | 1.51 ms | 3.24 ms | 547 µs |
| 1,000 | quickset, plan tier | 1,000 | 0.75 ms | 1.77 ms | 3.92 ms | 454 µs |
| 2,000 | Django-Bolt | 2,000 | 1.63 ms | 3.79 ms | 37.98 ms | 458 µs |
| 2,000 | quickset, plan tier | 2,000 | 0.92 ms | 3.14 ms | 53.82 ms | 338 µs |
| 2,500 | Django-Bolt | 2,251 | 1946.92 ms | 3032.30 ms | 3093.31 ms | 529 µs |
| 2,500 | quickset, plan tier | 2,500 | 1.12 ms | 24.25 ms | 130.72 ms | 302 µs |
