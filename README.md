<p align="center">
  <img src="docs/assets/logo.svg" width="96" alt="quickset">
</p>

# quickset

Serve a Django-Bolt read route from SQL that is captured once, on Django's
own connection or from a Rust executor, with the same response as before.

> **Status: alpha (0.2).** The `plan` tier works with Django-Bolt 0.13.0 or
> later. Its event-loop form and the `native` tier need Django-Bolt 0.14.0 or
> later. The table under "Install" has the details.

```python
from django_bolt import BoltAPI
from quickset import Quickset

api = BoltAPI()
quickset = Quickset(api)


@quickset.get("/articles")
async def list_articles(min_score: int = 0) -> list[ArticleOut]:
    return Article.objects.filter(published=True, score__gte=min_score).order_by("id")
```

This is an ordinary [Django-Bolt](https://github.com/dj-bolt/django-bolt)
handler that returns a QuerySet. The only change is the decorator:
`@quickset.get` in place of `@api.get`.

## Install

```bash
pip install django-quickset
```

The development version installs from this repository:
`pip install "django-quickset @ git+https://github.com/YasserShkeir/quickset"`.

Add `"quickset"` to `INSTALLED_APPS`, for the command
`python manage.py quickset check`. It needs Python 3.12 or later and Django 5.2
or later. PostgreSQL is the only database that is tested.

What you get depends on your Django-Bolt:

| With | You get |
| --- | --- |
| django-bolt 0.13.0 or later | The `plan` tier, on threads. On a 10-row route with django-bolt 0.13.0 it answered 5,499 requests a second where Django-Bolt answered 2,745. |
| django-bolt 0.14.0 or later, and `BOLT_ASYNC_ORM_ON_LOOP = True` | The `plan` tier on the event loop |
| django-bolt 0.14.0 or later, and `pip install "django-quickset[native]"` | The `native` tier |

The `[native]` extra adds [quickset-native](https://pypi.org/project/quickset-native/),
the Rust executor. It has wheels for Linux (glibc) and macOS, on x86-64 and
arm64, so no Rust toolchain is needed there. A route uses it only when you ask
for the `native` tier.

[examples/blog](examples/blog) is a small project that starts with one command.

## What changes for a request

<p align="center"><img src="docs/assets/request-path.svg" width="880" alt="Three lanes, one for each way to serve a request. Django-Bolt alone reads the request, builds the QuerySet, compiles it to SQL, runs the query, then checks the rows and writes the JSON. On the plan tier of quickset, building and compiling are replaced by one step: pick the recorded statement and bind the values. On the native tier, everything except the query runs in Rust. Each lane shows its measured CPU time."></p>

With `@api.get`, every request builds the QuerySet and compiles it to SQL
again, and the SQL is almost always the same text. That is most of the work:
in a loop with no HTTP, on SQLite, a 10-row read took 200 µs through the ORM
and 42 µs with the same SQL on Django's cursor
([docs/FINDINGS.md](docs/FINDINGS.md)).

With `@quickset.get`, that work happens a few times when the server starts.
Each request then runs the recorded statement:

- on the **`plan` tier**, in Python, on a connection of Django;
- on the **`native` tier**, in Rust, with no Python for the request.

The response must stay the same: the same status, the same content type and
the same bytes. So quickset does this only for queries that run Django's own
code and nothing else, with lookups that its tests compare with Django. Any
other route is registered as a normal Django-Bolt route, and quickset says why.
This rests on checks and tests, not on a proof.

> **Use 0.2.1 or later.** Versions 0.1.0 to 0.2.0 could return wrong rows for a
> route that filters with a custom or third-party field or lookup, that reads
> request state from an attribute such as `connection.tenant`, or that uses a
> parameter as a JSON key ([CHANGELOG.md](CHANGELOG.md)).

## How it works

<p align="center"><img src="docs/assets/how-it-works.svg" width="880" alt="Two phases. When the server starts, once for each route: check the code, run it twice with sample values, compare the SQL that Django wrote, and keep a plan. For each request: pick the case, bind the value, run the recorded SQL, and write the JSON. If a check fails, the route stays an ordinary Django-Bolt route."></p>

Nothing parses SQL, and no Python is translated to Rust. Django writes the
SQL, and quickset compares what it wrote.

**1. Check the code.** quickset reads the source of the function. It may
assign, return, call the Django ORM through a stock manager, and use its
parameters. A clock, the current request, a custom manager, a branch, a loop
or Python arithmetic on a parameter is refused. The sample runs cannot detect a
value that comes from one of them, and the recording would freeze it:

```python
Article.objects.filter(day=date.today())          # the day of the capture, for ever
Article.objects.filter(tenant=current_tenant())   # the tenant of the capture, for every request
```

**2. Run it twice.** quickset calls the function with two different sample
values for each parameter, and asks Django to compile each QuerySet. This is
`list_articles` in the test project of this repository:

```text
run 1, min_score=1
    ... WHERE ("project_article"."published" AND "project_article"."score" >= %s) ORDER BY 1 ASC
    %s = Int4(1)

run 2, min_score=32766
    ... WHERE ("project_article"."published" AND "project_article"."score" >= %s) ORDER BY 1 ASC
    %s = Int4(32766)
```

Two values cannot stand for all of them when unknown code handles them. A
field of a third-party package can rewrite some values, and a custom lookup can
read the current tenant, and neither is visible in the function. So quickset
watches which Python code runs while Django builds and compiles the query. If
it sees code that is not Django's, the route is refused. A lookup of Django must also be
on a [list](src/quickset/watch.py), and a test compares each one on that list
with Django, for values that the runs never used.

**3. Compare the SQL.** The text is the same, and the placeholder holds the
sample of `min_score` in both runs. So that is where `min_score` is bound, with
the `Int4` wrapper that Django put around it. A placeholder with the same value
in both runs is a constant. Anything else is a value that Django derived from
the parameter (`icontains` wraps the text in `%`), and the route is not
eligible. The two runs also use different time zones, so a statement that
contains the active time zone is found and refused. A sample string has the
characters that Django escapes for a LIKE, and one more run has every string
empty, so a value that Django changes for some strings only is seen too.

**4. Keep the plan.** Django does not always write the same text for one
QuerySet. It depends on the value:

| `min_score` | What Django writes | What the plan keeps |
| --- | --- | --- |
| below −2,147,483,648 | `WHERE published`. The condition is dropped, because every `integer` passes. | a statement with nothing to bind |
| −2,147,483,648 to 2,147,483,647 | `WHERE (published AND score >= %s)` | a statement that binds `min_score` |
| above 2,147,483,647 | no query. No `integer` can pass. | "empty": answered with no query |

One fixed statement would be wrong for two of the three ranges. So a plan
holds one statement for each range, and a request picks its range first. A
`bool` has two: `WHERE published` and `WHERE NOT published`.

**For each request.** `GET /articles?min_score=5` is in the second range. On
the `plan` tier, quickset binds 5 as Django would, runs the statement on
Django's connection, and hands the rows to Django-Bolt, which validates and
encodes them as before. On the `native` tier, the Rust executor does the same
and writes the JSON as msgspec does, byte for byte.

More detail, and the reason for each check: [docs/DESIGN.md](docs/DESIGN.md).

## Which tier serves a route

<p align="center"><img src="docs/assets/tiers.svg" width="880" alt="Four checks, in order. Does the function only build a QuerySet from its parameters? Does Django write the same SQL for every value in a range? A no to either keeps the route on the orm tier. Did you ask for the native tier? Is the route public, on PostgreSQL, with column types the executor writes? A no to either keeps the route on the plan tier. Four yeses give the native tier."></p>

| Tier | What it does | Needs |
| --- | --- | --- |
| `orm` | Django builds the query for each request. This is plain Django-Bolt. | nothing |
| `plan` | Runs the recorded statement on a connection of Django: on a thread, or on Django-Bolt's event loop when the project sets `BOLT_ASYNC_ORM_ON_LOOP`. Validation, JSON, authentication, logs and OpenAPI are unchanged. | django-bolt 0.13.0 or later; the event loop needs 0.14.0 |
| `native` | Runs the recorded statement from Rust and writes the JSON there. No Python runs for the request. | django-bolt 0.14.0 or later, PostgreSQL, a public route |

The default is `plan`. `native` is opt-in: `Quickset(api, tier="native")`, or
`tier="native"` on one route. `require="plan"` makes a route fail at startup
instead of falling back.

A command lists every route, its tier, and what keeps it off the next one.
With `--fail-under plan` it fails a CI build.

```text
$ python manage.py quickset check
GET /articles                            native  blog.api.list_articles
GET /prices                              plan    blog.api.prices
    not native: the column 'price' is a DecimalField, which the native executor does not read yet
GET /search                              orm     blog.api.search
    not plan: the query uses a value that is computed from a parameter (for example a contains lookup), which a fixed statement cannot reproduce
```

## Measured

<p align="center"><img src="docs/assets/demo.gif" width="880" alt="A terminal recording. One Django-Bolt server on its master branch serves one route three ways. wrk measures plain Django-Bolt with event-loop reads at about 4,300 requests a second, the plan tier of quickset at about 17,000 and the native tier at about 63,000. Then curl and sha256sum show that all three return the same bytes."></p>

The recording is `bench/demo.sh`, as it ran on 2 December 2026 on Django-Bolt's
master branch, on a laptop: one server, single runs of three seconds. The table
below is from another machine, a smaller one, so its figures are lower.

<!-- benchmark:start -->
Requests per second, and the server's CPU time for one request, with the
releases on PyPI: django-bolt 0.14.0 and Django 6.1.4, on 27 December 2026.

| Served by | 10 rows | 100 rows | 1 row by its key |
| --- | ---: | ---: | ---: |
| Django alone, one gunicorn worker | 772 (1,099 µs) | 593 (1,441 µs) | 900 (951 µs) |
| Django-Bolt | 1,223 (954 µs) | 866 (1,312 µs) | 1,423 (837 µs) |
| Django-Bolt, reads on its event loop | 1,508 (663 µs) | 950 (1,052 µs) | 2,202 (455 µs) |
| quickset, `plan` tier | 2,834 (456 µs) | 1,431 (861 µs) | 3,436 (388 µs) |
| quickset, `plan` tier, reads on the event loop | 5,541 (181 µs) | 1,862 (537 µs) | 7,304 (137 µs) |
| quickset, `native` tier | 8,784 (115 µs) | 3,142 (205 µs) | 9,171 (94 µs) |

<p align="center"><img src="docs/assets/benchmark-list-throughput.svg" width="720" alt="Requests per second on a 10-row route, for each variant"></p>
<!-- benchmark:end -->

This ran on a GitHub Actions machine with four arm64 CPUs, and
[the run is public](https://github.com/YasserShkeir/quickset/actions/runs/52098818667).
It ran on three such machines, and the table is the first of them. On the
10-row route the `plan` tier answered 2.3 times the requests of Django-Bolt on
all three, 4.5 to 4.8 times with event-loop reads, and the `native` tier 7.2 to
7.5 times. Django alone scales by adding worker processes, and so do the
others: read the table as what one process does, and what a request costs.

One server process, PostgreSQL in a second container, on the same machine.
Every variant returned the same bytes. The numbers compare the variants on
that machine. They are not a forecast for another one: on a faster laptop,
with Django-Bolt's master branch of 2 December, the same routes gave higher
figures and other ratios. The full tables, the conditions and how to read them
are in [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

Readers asked three more questions, and
[docs/BENCHMARKS.md](docs/BENCHMARKS.md) has the answers, measured on
9 December 2026 with django-bolt 0.13.0. Where the time goes:
building and compiling the QuerySet, with Django's evaluation around it, is
about 180 µs of CPU for one 10-row read, which the plan tier does not spend.
The saving held in every one of five fresh server processes. And at a steady
1,000 requests a second, far below the limit, the latency is the same: the
saving shows as spare CPU, and near the limit of one process.

Run it yourself: `make build`, then `make bench`, which measures every row but
Django alone (`make bench-django` has that one). Or fork the repository and
start the workflow "Benchmark" under Actions, which measures all six. With fewer than 11 CPUs in
Docker, `make bench` runs without pinning the CPUs, and says so.

## What a route must be

A route reaches the `plan` tier when:

- its parameters are plain `int`, `str` or `bool`, from the path or the query;
- its response is `list[Struct]` or `Struct`, with no nested Struct;
- its function only builds a QuerySet from its parameters: no branch, no clock,
  no request state, no custom manager, no arithmetic on a parameter, and no
  parameter given to an expression other than `Q`, `Value`, `When` or
  `SearchQuery` (see
  "Purity" in [docs/DESIGN.md](docs/DESIGN.md));
- its query runs only Django's own code: no field or lookup, of the project or
  of a package, that prepares a value, names a column type or writes SQL
  itself;
- the SQL does not depend on a value in a way quickset cannot reproduce
  (`icontains`, a slice with a parameter, a `__date` lookup).

It reaches the `native` tier when, in addition, it has no authentication or
guards, its columns are integers, text, bools, `timestamptz`, `date` or `uuid`,
and PostgreSQL has described every statement. The full list is in
[docs/DESIGN.md](docs/DESIGN.md).

Some common cases:

| The route has | It is served by | Why |
| --- | --- | --- |
| `filter(day=date.today())` | `orm` | The day would be frozen at startup. Use `Now()`, which the database evaluates for each query. |
| `filter(tenant=current_tenant())` | `orm` | Request state. Every request would get the tenant of the capture. |
| `filter(tenant=connection.tenant)` | `orm` | An attribute of an object can be request state. A constant of a module, a class or the settings is fine. |
| a custom manager, `Article.published.all()` | `orm` | A manager can hide a clock or request state. |
| `filter(phone=q)` on the `PhoneNumberField` of django-phonenumber-field | `orm` | The field rewrites a valid number and keeps other text. That is code quickset has not checked. |
| a custom lookup, transform or expression that has code | `orm` | It can read the clock or the current tenant, or treat one value differently. |
| a field subclass that only changes saving or forms | `plan` | None of its code runs for a read. |
| `filter(title__icontains=q)` | `orm`, for now | Django derives the bound value from `q`. |
| `filter(title__iexact=q)` on SQLite or MySQL | `orm` | There the lookup is a LIKE, and Django escapes the value. On PostgreSQL the value is bound as it is, and the route qualifies. |
| `filter(score__gte=min_score * 2)` | `orm` | Django must be given the parameter itself. `F("score") + step` is fine. |
| a list from the request, `filter(id__in=ids)` | `orm` | A parameter is one `int`, `str` or `bool`. A list changes the number of placeholders. |
| `in_bulk()`, `prefetch_related()`, `count()`, `get()` | `orm` | They send queries of their own. A route returns one lazy QuerySet. |
| a `Lexeme` in a full-text search | `orm` | Django builds the bound string from the term itself. A plain `SearchQuery(term)` qualifies. |
| a request value beside a smaller column, `Coalesce("rank", Value(fallback))` | `plan` | PostgreSQL reads the value as the column's type, a `smallint`, and a request can hold more. |
| a slice with a parameter, `[:limit]` | `orm`, for now | Django writes the number into the SQL text. |
| `auth=` or guards | `plan` | Django-Bolt runs no authentication for a native route. |
| a `DecimalField` or `JSONField` column | `plan`, for now | The native executor does not write them yet. |

**Behind PgBouncer.** CI runs every tier through PgBouncer 1.25 in transaction
mode, once with `max_prepared_statements` set and once without it. The `plan`
tier uses Django's own connection, so it works where Django works. The
`native` tier opens its own connections:

- By default it prepares each statement once on each connection and keeps it.
  A PgBouncer that keeps prepared statements (`max_prepared_statements` above
  0, PgBouncer 1.21 or later) handles that.
- Behind a pooler that keeps none, set `DISABLE_SERVER_SIDE_CURSORS = True` on
  the database, as Django's documentation asks for transaction pooling anyway.
  The executor then sends each query as an unnamed statement, in one message.
  `QUICKSET = {"NATIVE_PREPARED_STATEMENTS": False}` does the same on its own.

**After a migration.** When a migration changes a column under a running
server, the native tier prepares its statement again. An integer column of
another width is the same integer in the JSON, and a parameter is sent in the
column's new type when its value fits, as an old Django process would bind
it. A change to a type that the route cannot return, such as integer to text,
answers 500, and so does Django-Bolt.

## Run the tests and the benchmark

Everything runs in Docker. Nothing is installed on the host, and no port is published.

```bash
make build            # once: builds the image (a few minutes)
make test             # every test: the oldest django-bolt that is supported, the newest that is tested, and that one with reads on the event loop
make bench            # the benchmark: every row of the table but Django alone, on django-bolt from PyPI
make bench-released   # only plain Django-Bolt and the plan tier on threads
make bench-django     # Django alone, on gunicorn and uvicorn, next to django-bolt from PyPI
```

See [docs/TESTING.md](docs/TESTING.md).

## Documents

- [docs/DESIGN.md](docs/DESIGN.md): how it works and why
- [docs/PLAN.md](docs/PLAN.md): what is done, what is next, what is decided
- [docs/TESTING.md](docs/TESTING.md): the test environment and what is tested
- [docs/FINDINGS.md](docs/FINDINGS.md): the facts it rests on, with sources
- [docs/BENCHMARKS.md](docs/BENCHMARKS.md): the measurements
- [CHANGELOG.md](CHANGELOG.md), [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md)

## How it was built

quickset was built with a lot of help from an AI coding assistant, Claude
Code, which wrote most of the code. Do not take its correctness on trust for
that reason, or for any other. The rule of the project is that no request may
get a different answer, and the tests check it: each test route exists once
for every tier, every request goes to all of them, and the status, the content
type and the bytes must be equal ([docs/TESTING.md](docs/TESTING.md)).

## Licence

MIT. quickset is not affiliated with Django-Bolt or with Django.
