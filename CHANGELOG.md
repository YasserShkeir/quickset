# Changelog

Every change that a user of quickset can notice is listed here. The format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the
versions follow [semantic versioning](https://semver.org/). Before 1.0, a new
minor version may change the API.

## [Unreleased]

## [0.2.1] - 2026-12-27

### Security

- A route whose query uses a custom or third-party field, lookup or expression
  could be served from a recorded statement that is wrong for other requests,
  with no error. Every version from 0.1.0 to 0.2.0 is affected, on the `plan`
  and `native` tiers. A lookup that reads the current tenant kept the tenant of
  the capture, so a request could get the rows of another tenant. With
  django-phonenumber-field, a number that the field rewrites found no row.
  quickset now watches the Python code that runs while Django builds the query,
  and a route that runs other code stays on the `orm` tier. `quickset check`
  names the function. Jacob Walls asked the question that found this.
- A route that read request state from an attribute, such as
  `filter(tenant=connection.tenant)` or an attribute of a `threading.local`,
  kept the value of the capture for every request. Only constants of a module,
  a class or the settings are accepted now.
- A module-level `Q` that held a lazy value or a list kept the value of the
  capture. It is refused now. Use a tuple for a constant.
- A `str` parameter used as a JSON key, `KeyTextTransform(key, "data")`, found
  other rows for a key that looks like a number. A parameter may now go only to
  the expressions that the tests compare with Django: `Q`, `Value`, `When`,
  `SearchQuery` and an operand of `F()`.

  All of these affect 0.1.0 to 0.2.0. If you cannot upgrade, set `tier="orm"` on
  each route that does one of them.

### Changed

- A lookup of Django must be on a list, and each one on it is compared with
  Django in the tests. Lookups of `django.contrib.postgres`, other than
  full-text search, and of GeoDjango now keep a route on the `orm` tier.
- A query that depends on the active language, and a function with a decorator
  that runs code of its own, stay on the `orm` tier.

### Fixed

- A route function behind `functools.lru_cache` raised `TypeError` when it was
  declared. It is now served on the `orm` tier.

- The benchmark of the README is a run on django-bolt 0.14.0 from PyPI, on
  machines of GitHub Actions, where anyone can read the log. The workflow
  "Benchmark" repeats it. The results of 2 December stay in
  `docs/BENCHMARKS.md`.

## [0.2.0] - 2026-12-27

### Added

- `quickset-native`, the Rust executor of the `native` tier, as a package with
  wheels for Linux (glibc) and macOS, on x86-64 and arm64. The extra
  `django-quickset[native]` installs it with a django-bolt that has native
  routes. No Rust toolchain is needed.
- quickset checks that the executor reads the format that it writes. When the
  two packages do not match, the route stays on the `plan` tier, and
  `quickset check` names both versions.

### Changed

- The event-loop form of the `plan` tier and the `native` tier now run on a
  release of Django-Bolt: 0.14.0, of 2026-12-13, has `BOLT_ASYNC_ORM_ON_LOOP`
  and native routes. quickset is tested on django-bolt 0.14.0 from PyPI, every
  tier, and on 0.13.0, the Python tiers. The executor is built against the
  commit of release 0.14.0.
- `quickset check` names that release when a django-bolt has no native routes.

## [0.1.2] - 2026-12-09

### Added

- `NATIVE_PREPARED_STATEMENTS`: with False, the native executor sends each
  query as an unnamed statement, with parse, bind and execute in one message,
  for a pooler in transaction mode that keeps no prepared statements. When it
  is not set, it follows `DISABLE_SERVER_SIDE_CURSORS` of the database, which
  Django's documentation asks for behind such a pooler.
- CI runs every tier through PgBouncer 1.25 in transaction mode, once with
  `max_prepared_statements` and once without (`scripts/pgbouncer`).
- `make bench-stages`, `make bench-spread` and `make bench-latency`: where the
  time of one read goes, stage by stage; the CPU figure across fresh server
  processes; and the latency at fixed request rates, with oha.
- Tests for cases that readers asked about, with no change in behaviour: a
  negated condition on a nullable column, two values in one IN list, request
  values inside CASE and COALESCE, and PostgreSQL full-text search with and
  without `Lexeme`.

### Fixed

- After a migration changed a column under a running server, a native route
  answered 500 until a restart. The executor now prepares the stale statement
  again, reads an integer column at its new width, and sends a parameter in
  the column's new type when the value fits. If a pooler still gives the stale
  statement, that statement is sent unnamed until a restart.
- The check at startup sent `DEALLOCATE` for the statement that it described,
  which a pooler that renames statements passes to another one. It now
  describes the unnamed statement inside a transaction that it rolls back.

## [0.1.1] - 2026-12-03

### Added

- `make bench-django`: the benchmark's queries as plain Django views on
  gunicorn and uvicorn, next to Django-Bolt. The results are in
  `docs/BENCHMARKS.md`, under "Django alone".
- `make bench-prepared`: what a prepared statement in PostgreSQL saves, next to
  what the plan tier saves. Plain Django, Django-Bolt and the plan tier run with
  prepared statements off and on, beside plain Django views whose SQL is fixed
  once. The results are in `docs/BENCHMARKS.md`, under "Prepared statements".

### Fixed

- A `str` parameter in a lookup whose value Django escapes was bound without
  the escaping. On SQLite, MySQL and other databases where Django writes
  `iexact` as a LIKE, Django escapes `%`, `_` and `\` in the value, and the
  plan tier did not. Such a route could return other rows than Django for a
  value with one of those characters. It is now refused and stays an ordinary
  Django-Bolt route. PostgreSQL, the only database that is tested, was not
  affected: there Django binds the value as it is.

### Changed

- The sample strings of a capture carry the characters that an escape or a
  normaliser changes, and the two samples of a string differ in length and at
  every index. One more run has every string empty. A value that Django
  derives from a string for some strings only is now seen, and the route is
  refused.
- Python arithmetic on a parameter (`score % 7`, `-score`) and a value that a
  constructor builds from one (`date(year, 1, 1)`) are refused by the source
  check, with the reason `not-pure`. They were refused before as
  `derived-value`, except where two samples happened to give the same result.
  An operand of an ORM expression, as in `F("score") + step`, is still allowed.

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

[Unreleased]: https://github.com/YasserShkeir/quickset/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/YasserShkeir/quickset/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/YasserShkeir/quickset/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/YasserShkeir/quickset/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/YasserShkeir/quickset/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/YasserShkeir/quickset/releases/tag/v0.1.0
