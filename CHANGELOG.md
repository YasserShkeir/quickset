# Changelog

Every change that a user of quickset can notice is listed here. The format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the
versions follow [semantic versioning](https://semver.org/). Before 1.0, a new
minor version may change the API.

## [Unreleased]

### Added

- `make bench-django`: the benchmark's queries as plain Django views on
  gunicorn and uvicorn, next to Django-Bolt. The results are in
  `docs/BENCHMARKS.md`, under "Django alone".
- `make bench-prepared`: what a prepared statement in PostgreSQL saves, next to
  what the plan tier saves. Plain Django, Django-Bolt and the plan tier run with
  prepared statements off and on, beside plain Django views whose SQL is fixed
  once. The results are in `docs/BENCHMARKS.md`, under "Prepared statements".

## [0.1.0] - 2026-12-02

The first release.

### Added

- `Quickset(api)` and `@quickset.get(...)`: declare a read route that returns a
  QuerySet. quickset records the SQL that Django writes for it when the server
  starts, and serves each request from the recording.
- The `plan` tier: the recorded statement runs on a connection of Django, on a
  thread, or on Django-Bolt's event loop where the project sets
  `BOLT_ASYNC_ORM_ON_LOOP` (django-bolt's master branch).
- The `native` tier: a Rust executor behind a Django-Bolt native route. It is
  opt-in, for public routes on PostgreSQL, and needs django-bolt's master
  branch. This release has no wheel for it: build it from `native/`.
- One recorded statement for each range of values where Django writes other
  SQL: `True` and `False`, and an `int` outside the range of its column.
- A check of the function's source. A clock, the state of the request, a custom
  manager, a branch or a loop keeps the route on the `orm` tier.
- `tier=` to set the highest tier of a route or of a `Quickset`, and
  `require=` to make startup fail when a route does not reach a tier.
- `python manage.py quickset check`, with `--fail-under` for CI: the tier of
  each route, and what keeps it off the next one.
- The `QUICKSET` setting: `TIER`, `MAX_CASES`, `NATIVE_POOL_SIZE`,
  `NATIVE_WORKER_THREADS`, `NATIVE_ALLOW_CONNECTION_RECEIVERS`.

[Unreleased]: https://github.com/YasserShkeir/quickset/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/YasserShkeir/quickset/releases/tag/v0.1.0
