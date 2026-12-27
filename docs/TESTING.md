# Testing

Everything runs in Docker, so the host needs only Docker and `make`.
Nothing is published on a host port.

```bash
make build           # once: builds the image; a few minutes
make test            # every test, in all three runs (see below)
make bench           # the benchmark and its charts; about 15 minutes
make bench-released  # only plain Django-Bolt and the plan tier on threads; about 5 minutes
make bench-django    # Django alone, next to django-bolt from PyPI; about 10 minutes
make bench-prepared  # prepared statements in PostgreSQL, off and on, next to the plan tier; about 20 minutes
make bench-stages    # where the time of one 10-row read goes, stage by stage, with no HTTP; about 2 minutes
make bench-spread    # the CPU figure across five fresh server processes for each variant; about 10 minutes
make bench-latency   # the latency at fixed request rates, with oha; about 5 minutes
make figures         # draw the charts and the README's diagrams again, with no new benchmark
make lint            # ruff, the format check and mypy
make shell           # a shell in the container
make clean           # remove the containers, the volumes and the image
```

The workflow "Benchmark" (`.github/workflows/bench.yml`) runs the benchmark on
three machines of GitHub, for figures that do not depend on a busy laptop.
Start it by hand, or push a branch named `bench/<anything>`.

Pass arguments to pytest with `ARGS`: `make test-released ARGS="tests/test_parity.py -k fuzz"`.

## Three runs, one image

The image has two Python environments, both with django-bolt from PyPI,
because quickset must work with the oldest Django-Bolt that it supports, which
has no native routes, and with the newest one.

| Run | django-bolt | Tiers that can run | Command | Tests |
| --- | --- | --- | --- | --- |
| `minimum` | 0.13.0 from PyPI, the oldest that is supported | `orm`, `plan` | `make test-minimum` | 391 pass, 28 skip |
| `released` | 0.14.0 from PyPI, with the executor built from `native/` | `orm`, `plan`, `native` | `make test-released` | 418 pass, 1 skip |
| `released`, reads on the event loop | the same, with `BOLT_ASYNC_ORM_ON_LOOP = True` | the same; the `plan` tier reads on the event loop | `make test-released-loop` | 419 pass |

`make test` runs all three. The counts are from 2026-12-27.

When a version in `docker/Dockerfile` changes, build the image again with
`make build`. `scripts/in-container` stops when the image and
`docker/Dockerfile` disagree, so that an old image cannot run the tests on
another django-bolt.

CI runs the `released` tests twice more, through PgBouncer in transaction mode
(`scripts/pgbouncer`, PgBouncer 1.25 on the runner): once through a PgBouncer
that keeps prepared statements (`max_prepared_statements = 200`), and once
through one that keeps none, with `DISABLE_SERVER_SIDE_CURSORS` on the
database, as Django's documentation asks for transaction pooling. The test
database is kept at the end of those runs (`QUICKSET_TEST_KEEPDB`): PgBouncer
keeps server connections to it, so it cannot be dropped. On 2026-12-27, on
django-bolt 0.14.0: 349 pass and 1 skip, then 348 pass and 2 skip.

The versions are arguments at the top of `docker/Dockerfile`. `native/Cargo.toml`
takes `bolt-native-abi` from the commit of the release that the `released`
environment installs: change both together.

`scripts/in-container released ...` compiles the native executor first
(`maturin develop --release`). The build output is in a Docker volume, so only
the first build is slow.

PostgreSQL 17 runs in a second container with its data in memory.

`make bench` adds `compose.bench.yaml`, which gives PostgreSQL its own CPUs.
It needs a Docker with 11 CPUs. On another machine, set `QUICKSET_DB_CPUS`, and
pass `--server-cpus` and `--load-cpus` to `bench/run.py`.

## What is tested

| File | What it checks | Needs |
| --- | --- | --- |
| `tests/test_params.py` | Which signatures are accepted, and the reason for each refusal | nothing |
| `tests/test_purity.py` | Which functions may be captured: 12 accepted, 32 refused, each refusal with its reason | Django |
| `tests/test_watch.py` | Fields, lookups, orderings, decorators and patches from outside Django: each one keeps the route on the `orm` tier | PostgreSQL |
| `tests/test_lookups.py` | Every lookup of each field in the model `EveryField`, and each expression that may take a parameter, compared with Django for about a hundred values, on PostgreSQL and SQLite | PostgreSQL |
| `tests/test_capture.py` | The statements and ranges of a plan, where each parameter is bound, column descriptions, and the values that Django treats in a way of its own (an escaped string, the empty string) | PostgreSQL |
| `tests/test_tiers.py` | The tier of each route in `tests/routes.py`, `tier=`, `require=`, the setting, and that the plan tier really reads on the event loop | PostgreSQL |
| `tests/test_parity.py` | **Every tier answers a request with the same bytes** | PostgreSQL |
| `tests/test_native.py` | When a route may be native; the executor without a server; its JSON against msgspec | `released` |
| `tests/test_command.py` | `manage.py quickset check` | PostgreSQL |
| `native/src/*.rs` | Request parsing and JSON writers, as Rust unit tests | `cargo test` |

### Parity is the main test

`tests/routes.py` declares 24 routes. `tests/conftest.py` declares all of them
three times, on three APIs: one allowed up to `orm`, one up to `plan`, one up to
`native`. `tests/test_parity.py` sends each request to every API and compares
the status, the content type and the body.

The `orm` tier is the reference. It is plain Django-Bolt.

- About 190 fixed URLs: the ends of each integer range, every way to write a
  bool, text that JSON must escape, the characters of a LIKE, bad escapes,
  repeated keys, values over the length limit, missing values. Five routes are
  cases that readers asked about: a negated condition on a nullable column, two
  values in one IN list, request values inside CASE and COALESCE, and a
  full-text search.
- Seven property tests (Hypothesis) that generate ints, text, bools and raw
  query strings.

`tests/dataset.py` writes the rows once for the session and commits them,
because the native executor reads the database on its own connections and cannot
see the transaction of a test. So the tests only read, and they do not use the
`django_db` marker.

### Running the Rust tests

```bash
docker compose run --rm dev bash -c "cd native && cargo test --release"
```

## Adding a route to the tests

Add the function to `tests/routes.py`, and a `RouteCase` with the highest tier
it should reach and, if it stops early, the code of the reason. Add URLs for it
to `URLS` in `tests/test_parity.py`. Nothing else is needed: the tier test and
the parity test pick it up.

## What is not tested

- Other databases than PostgreSQL. The plan tier does not depend on PostgreSQL,
  but nothing here runs it elsewhere.
- Django 5.2 and 6.0, and Python 3.12 and 3.14, in the image: it has Django 6.1
  and Python 3.13. CI runs the others.
- `runbolt --processes N` with more than one process, except in the benchmark,
  which uses one.
- TLS to the database: the native tier refuses it.
- Windows. The benchmark and the runs in Docker are on Linux. CI also runs the
  tests on macOS, with the wheel of the executor.

## Continuous integration

`.github/workflows/ci.yml` runs on every pull request and on `main`:

| Job | What it runs |
| --- | --- |
| Lint | `ruff check`, `ruff format --check` and `mypy`, as `make lint` does |
| Rust | `cargo fmt --check`, `cargo clippy` and the unit tests of the executor |
| Test, django-bolt from PyPI | The Python tiers on django-bolt 0.14.0, on Python 3.12 with Django 5.2, Python 3.13 with Django 6.0 and 6.1, and Python 3.14 with Django 6.1 |
| Test, django-bolt the oldest supported | The Python tiers on django-bolt 0.13.0, with Python 3.12 and Django 5.2, the oldest of each |
| Test, django-bolt from PyPI, every tier | Every tier on django-bolt 0.14.0 with the executor, on Python 3.13 and Django 6.1: on threads, with reads on the event loop, and twice through PgBouncer |
| Test, django-bolt master | What the job above runs, on django-bolt built from source at a pinned commit. The branch rule of the repository requires a check with this name. The commit is the one of release 0.14.0. A later commit of the master branch can be put there to try a change before its release. |
| Wheel (one job for each of Linux and macOS, x86-64 and arm64) | Builds the wheel of the executor, installs it with `django-quickset[native]`, checks that quickset accepts it, and runs every tier on it. The jobs are spread over Python 3.12 to 3.14 and Django 5.2 to 6.1. A release uploads these wheels. |

The versions that `pyproject.toml` declares are the ones in this table. The
version of django-bolt is written in `docker/Dockerfile` and in
`.github/workflows/ci.yml`. The commit of that release is written in
`native/Cargo.toml`, and the commit of the master job in
`.github/workflows/ci.yml`. They change together, with the table at the top of
this document.

`.github/workflows/publish.yml` releases a version when a tag such as `v0.1.0`
is pushed. It runs the jobs above first, checks that the tag is the version of
both packages (`src/quickset/__init__.py` and `native/Cargo.toml`), and uploads
to PyPI by trusted publishing: `quickset-native` first, then `django-quickset`.
