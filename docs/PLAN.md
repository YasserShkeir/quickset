# Plan

What is built, what comes next, and what is decided.
For how it works, see [DESIGN.md](DESIGN.md). For the facts it rests on, see [FINDINGS.md](FINDINGS.md).

Last updated: 2026-12-20.

## Where it stands

quickset 0.1.0 is the first release. The Python package is on PyPI as
`django-quickset`. The native executor is built from this repository.

| Part | State |
| --- | --- |
| Capture, purity check, plans with cases | Done, tested |
| `orm` and `plan` tiers | Done. They run on django-bolt 0.13.0 and later. |
| `plan` tier on Django-Bolt's event loop | Done. With `BOLT_ASYNC_ORM_ON_LOOP` (django-bolt 0.14.0 or later), the statement goes out through `async_orm.fetch`, the function Django-Bolt uses for its own fixed statements. |
| `native` tier (Rust executor) | Done for `int`, `str` and `bool` parameters and for integer, text, bool, `timestamptz`, `date` and `uuid` columns. It needs django-bolt 0.14.0 or later. |
| `manage.py quickset check` | Done |
| Test environment (Docker, two django-bolt versions, three runs) | Done: `make test` |
| Benchmark | Done: `make bench`, results in [BENCHMARKS.md](BENCHMARKS.md) |
| Packaging | The Python package is on PyPI, and CI runs every test. The native executor has no wheel yet ("Next", 1). |

## Decisions

Each is open to change.

- **A separate add-on**, not a part of Django-Bolt. It can refuse routes freely
  and move at its own pace, and it adds no weight to the framework.
- **Capture, do not compile.** No Python is translated to Rust. The SQL that
  Django writes is recorded, and one generic executor runs it. Users need no
  Rust toolchain.
- **The default ceiling is `plan`.** The native tier is opt-in, because a native
  route is not in Django-Bolt's access log or OpenAPI document.
- **The plan tier on the event loop is the tier to recommend** on a Django-Bolt
  that has `BOLT_ASYNC_ORM_ON_LOOP`. In the benchmark it removes most of the CPU
  of a request (391 µs to 68 µs on a 10-row route; the native tier reaches
  42 µs), and it changes nothing else about the route. The native tier is for
  the busiest public routes: it needs no Python at all, so one process uses
  several cores.
- **Fail closed.** A route that quickset cannot prove safe stays an ordinary
  Django-Bolt route, and says why.
- **Sample tracing over SQL analysis.** Django itself decides what the SQL is.
  quickset compares runs and never parses a statement.
- **A narrow purity rule.** Custom managers and helper calls are refused, because
  either can read the clock or the current request.

## Next

In order. Each item is small enough to finish and test on its own.

1. **Wheels for the native executor:** `quickset-native` (abi3, Linux and
   macOS, x86-64 and arm64). Django-Bolt released native routes in 0.14.0, on
   2026-12-13, so nothing waits on Django-Bolt any more. Until the wheels
   exist, the executor is built from this repository, against the commit of
   that release.
2. **`manage.py quickset verify`.** Send generated requests to each tier of every
   route and compare the bytes, as `tests/parity.py` does. It lets a project prove
   parity on its own data before it switches a route on.
3. **Pagination.** `limit` and `offset` parameters with bounds, added by quickset
   as `LIMIT $n OFFSET $m`. Today a slice with a parameter is not eligible,
   because Django writes the numbers into the SQL text.
4. **`contains`, `startswith`, `endswith`.** Recognize Django's wrapper
   (`%` + escaped text + `%`) and apply it at request time. Search-as-you-type
   routes are hot, and today they stay on the `orm` tier.
5. **More native column types:** `numeric` (as Python prints a `Decimal`),
   `float8`, `jsonb`, `time`. Each needs its writer checked against msgspec with
   a property test, as the existing ones are.
6. **More parameter types:** `uuid`, `date`, `datetime`, and `T | None`. `None`
   is its own case, because Django writes `IS NULL`.
7. **The active time zone as a bound value** on the plan tier, so that `__date`
   lookups become eligible.
8. **TLS** for the native executor (`tokio-postgres-rustls`), and a Unix socket.
9. **A lock file.** `quickset check --write` records each plan and what
   PostgreSQL described. Startup then needs no database connection, and a
   deployment fails early when a migration changed a plan.

## Later

- An opt-in marker for a custom manager method that is pure, so that
  `Article.published.all()` can be captured.
- Authenticated native routes. This depends on Django-Bolt (see below).
- A count query for a paginated envelope.
- Variants for MySQL and SQLite on the plan tier. The capture code is not
  specific to PostgreSQL, but only PostgreSQL is tested.

Asked for by readers in December 2026:

- Done on 2026-12-09: **the native tier behind PgBouncer** (the unnamed
  statement for the check at startup, `NATIVE_PREPARED_STATEMENTS`, and CI
  through PgBouncer in transaction mode both ways), and **a migration without
  a restart** (the stale statement is prepared again; see "Known differences"
  in DESIGN.md).
- **The benchmark.** A breakdown of one request by stage (building the
  QuerySet, compiling it, the database, the rows, the JSON), the spread of the
  CPU figure across runs and across fresh processes, a route with some hundred
  rows, and the latency at a fixed request rate.
- **How much memory a plan takes**, measured, and what happens with libraries
  that change managers, routers or connections.

## Questions for Django-Bolt

These would let quickset do more. Each is for Django-Bolt's maintainers to
decide.

1. An option that runs Django-Bolt's own authentication, guards and rate limits
   before a native handler. Today a native route has none, so quickset only
   makes public routes native.
2. For the database of a native handler: the loop connections of
   `BOLT_ASYNC_ORM_ON_LOOP`, or a shared pool such as django-vpg's.
3. `bolt-native-abi` on crates.io. Native routes are in a release since 0.14.0.
4. An OpenAPI entry and an access-log line for a native route.
5. A way for a native handler to decline a request, so that it can hand a value
   it does not know back to the Python route.

## Risks

- **Native routes are new.** Django-Bolt released them in 0.14.0, on
  2026-12-13. `bolt-native-abi` is not on crates.io, so the executor takes it
  from the repository of Django-Bolt. The `plan` tier does not depend on them.
- **The native tier mirrors Django-Bolt.** Request parsing and error texts are
  copied from one commit. Releases 0.13.0 and 0.14.0 already differ in the text
  of a 422. The parity tests catch a drift, but someone must run them against
  each new Django-Bolt.
- **Django-Bolt is moving the same way.** `BOLT_ASYNC_ORM_ON_LOOP` (0.14.0) sends
  the query from Rust. If Django-Bolt later caches the SQL itself, the `plan`
  tier loses most of its value.
- **A small audience today:** projects on Django-Bolt with a hot read route.

## Open questions

- **Which of "Next" matters most.** A report of a route that quickset refuses
  is the best guide: please open an issue with the output of
  `python manage.py quickset check`.
