# Findings

The facts that quickset rests on, with where each one comes from.
Checked on 2026-12-02 against the source of Django-Bolt at commit `f42ed9e`
(master, 2026-11-29) and release 0.13.0, Django 6.1.4, psycopg 3.3.9 and msgspec 0.23.0.
Django-Bolt 0.14.0 came out on 2026-12-13. Where a line names it, the fact was
checked again on 2026-12-20 with that release from PyPI.

## Django-Bolt

| Fact | Source |
| --- | --- |
| The repository moved to `github.com/dj-bolt/django-bolt`. MIT licence. | GitHub |
| "Only the handler and serialization steps run Python." | `docs/src/architecture.md` |
| **Native routes are in release 0.14.0** (2026-12-13). They were merged on 2026-11-08 (PR #415), and release 0.13.0 (2026-10-24) does not have them. `bolt-native-abi` is not on crates.io. | The `v0.14.0` and `v0.13.0` tags, the wheels on PyPI, crates.io |
| Native routes were proposed and written by a contributor, David Burke (GlitchTip), for a hand-written Rust handler with raw SQL. | Issue #407, PR #415 |
| A native route gets no authentication, guards, rate limits, Python middleware, parameter validation, access log or OpenAPI entry. | `docs/src/topics/native-routes.md` |
| The maintainer wrote that Rust reaching the same database with "some sense of models" would be a "cool feature as an optional part". | Issue #407, 2026-10-11 |
| `BOLT_ASYNC_ORM_ON_LOOP` (release 0.14.0; PR #974, 2026-11-29): Rust sends the query, but Django still builds the SQL and the rows for each request. | `CHANGELOG.md`, `src/pg.rs` |
| For `list[Struct]`, Bolt reads a returned QuerySet with `.values(*fields)`, keys each row by the wire name, validates with `msgspec.convert` and encodes with msgspec. | `python/django_bolt/_kwargs/extractors.py`, `serialization.py` |
| Bolt reads the **source** of a handler to decide whether it blocks. A `connections[...].cursor()` call marks it as blocking, so it runs on the ORM thread pool. | `python/django_bolt/analysis.py` |
| With no settings, a route still has one guard, `AllowAny`. | `compile_middleware_meta`, measured |
| Django-Bolt registers a `connection_created` receiver of its own. | `django_bolt.concurrency`, measured |
| Bolt leaves out an optional parameter that the request does not have: the handler's own default applies. | measured |

### What differs between releases 0.13.0 and 0.14.0

Found by running the same tests on both.

- **A renamed Struct field.** For a QuerySet with a Struct that has
  `rename="camel"`, 0.13.0 answers 500 (`Object missing required field`).
  0.14.0 returns the rows.
- **An `int` beyond 64 bits.** 0.13.0 answers 422. 0.14.0 accepts it, as Python does.
- **The text of a 422.** `invalid digit found in string` on 0.13.0,
  `expected a whole number such as 42 or -7` on 0.14.0.
- **Two invalid values in one request.** Bolt reports one of them, and which one
  changes between processes, on both versions.

## Django

| Fact | Why it matters |
| --- | --- |
| For a 10-row read, about 80% of the time is Django building the SQL again. Measured on SQLite, in a loop with no HTTP: 200 µs with the ORM, 42 µs with the same SQL on Django's cursor, 26 µs for the query alone. | This is the cost that the plan tier removes. |
| `filter(flag=True)` compiles to `WHERE flag`, and `False` to `WHERE NOT flag`. | A bool parameter changes the SQL text, so it needs one statement for each value. |
| An `int` outside the range of its column raises `EmptyResultSet` or `FullResultSet` in the lookup: Django sends no query, or drops the condition. | An int parameter needs one statement for each range. |
| With psycopg 3, Django binds an int for an integer column as `Int2`, `Int4` or `Int8`. | The plan must bind the same wrapper. |
| Django writes a slice (`[:n]`) into the SQL text, not into the parameters. | A slice with a parameter cannot be captured as one statement. |
| A `__date` lookup on a datetime puts the name of the active time zone into the parameters. | Such a statement depends on state outside the request parameters. |
| `iexact` is `UPPER(col) = UPPER(%s)` on PostgreSQL, with the value as it is. On SQLite it is `LIKE %s ESCAPE '\'`, and Django escapes `%`, `_` and `\` in the value. Checked with Django 6.1.4 on 2026-12-03. | A value can be derived for some strings only. A sample string must contain those characters, or the placeholder passes for the parameter. Version 0.1.0 had plain samples. |
| `filter(id__in=[a, b])` compiles to `IN (%s, %s)`, and to `IN (%s)` when `a == b`: Django removes duplicates. | The plan keeps two placeholders and binds the value twice. The text differs and the rows are the same. |
| `PhoneNumberField` (django-phonenumber-field) prepares `(201) 555-0123` as `+12015550123`, and keeps text that is not a number. Checked on 2026-12-27, quickset 0.2.0: the route was accepted, and that request found no row where Django found one. | A sample cannot vouch for code from outside Django. The query may run only Django's own code. |
| On Oracle, `filter(name="")` compiles to `IS NULL`. Read in `Query.build_lookup`, not run. | The empty string needs a run of its own. |
| `Lexeme.as_sql()` binds one string that Django builds in Python. Each term is quoted and its special characters become spaces: `Lexeme("cat") \| Lexeme("it's")` binds `('cat' \| 'it s')`. `Lexeme("")` raises. Django 6.1, `django/contrib/postgres/search.py`. | The placeholder never holds the request value, so the route is refused. A plain `SearchQuery(term)` binds the term as it is and qualifies. |
| Inside `COALESCE(smallint column, $1)`, PostgreSQL reads the parameter as a `smallint`, and Django writes the same SQL for any `int` there, so the value has no range. Checked with PostgreSQL 17 on 2026-12-09. | The native tier refuses such a route (`bind-range`), because a request can hold a value that it could not send. The plan tier binds as Django does. |
| A negated condition on a nullable column (`exclude(rank__gte=x)`) changes with the range of `x` as the condition itself does: no query below the column's range, no condition above it. | The same ranges serve it. The tests compare the rows with Django's at each end, with NULL rows in the table. |
| After `ALTER TABLE ... ALTER COLUMN ... TYPE`, executing a statement that was prepared before answers `0A000 cached plan must not change result type`, until it is prepared again. Through PgBouncer 1.25 with `max_prepared_statements`, preparing it again gives the same stale statement: PgBouncer keeps one server-side statement for each query text. Seen in CI on 2026-12-09. | The executor prepares a stale statement again once, then sends it unnamed. |
| Django turns psycopg's prepared statements off (`prepare_threshold = None`) and binds on the client, unless `OPTIONS` has `server_side_binding` and `prepare_threshold`. | A prepared statement is not what a Django project has by default. See "Prepared statements" in BENCHMARKS.md. |
| An integer expression such as `Count()` has the converter `int(value)`. A `JSONField` has `from_db_value`. On PostgreSQL the backend itself adds none. | The plan tier applies the converters of the field or the expression. |
| pytest-django creates the test database only for tests with the `django_db` marker. | The test session creates it itself (`tests/conftest.py`). |

## msgspec

Measured, and then checked with property tests against the Rust writers.

- A string escapes only `"`, `\` and the characters below U+0020: `\b`, `\t`,
  `\n`, `\f`, `\r`, and `\u00XX` in lower case for the others. `/`, DEL and
  every non-ASCII character are copied.
- A UTC datetime is `YYYY-MM-DDTHH:MM:SS`, then `.ffffff` (always six digits)
  when the microseconds are not zero, then `Z`.
- A year has four digits, with zeros in front.
- A UUID is lower case, with hyphens.

## Other work in the same space

- **django-vpg** (GlitchTip): a Rust PostgreSQL driver and Django database
  backend, with one connection pool that Python and Rust can both use.
- No public project captures a QuerySet's SQL to serve it from a native route.
  Checked on 2026-12-02 in the open pull requests, the branches, the issues and
  the discussions of Django-Bolt. The maintainer's roadmap board could not be read.
