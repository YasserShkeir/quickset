# Stages of one 10-row read

Written by `bench/stages.py`. Do not edit by hand.

| Condition | Value |
| --- | --- |
| date | 2026-12-09 16:36 UTC |
| machine | aarch64, 11 CPUs visible, Linux 6.12.54-linuxkit |
| python | 3.13.18 |
| django | 6.1.4 |
| msgspec | 0.23.0 |
| database | PostgreSQL in a second container, 2000 articles, the 10-row query of the benchmark |
| method | one process, no HTTP; each stage 2000 times a round, 9 rounds, the order of the two paths alternating; the median round. Elapsed time, and the CPU time of the process, which leaves out the wait for PostgreSQL |
| converters | none |

Microseconds for one read, the median round. CPU leaves out the wait for PostgreSQL.

| Stage | Django-Bolt, elapsed | Django-Bolt, CPU | Plan tier, elapsed | Plan tier, CPU |
| --- | ---: | ---: | ---: | ---: |
| build the QuerySet | 62.5 | 62.5 | — | — |
| compile it to SQL | 64.4 | 64.4 | — | — |
| bind the value | — | — | 0.2 | 0.2 |
| run it and fetch the rows | 124.6 | 52.5 | 123.0 | 53.1 |
| rows to dicts | 3.2 | 3.2 | 4.7 | 4.7 |
| validate (msgspec.convert) | 2.1 | 2.1 | 2.2 | 2.2 |
| encode JSON | 1.9 | 1.9 | 1.9 | 1.9 |
| **sum of the stages** | **258.8** | **186.7** | **132.0** | **62.1** |
| end to end, timed as one | 315.4 | 242.6 | 136.0 | 64.4 |
