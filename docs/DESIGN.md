# Design

How quickset works, and why each part is the way it is.
For what is done and what comes next, see [PLAN.md](PLAN.md).

## The idea in one paragraph

A read handler in Django-Bolt returns a QuerySet. For each request, Django builds
that QuerySet again and compiles it to SQL again, and the SQL is almost always the
same text. quickset runs the function a few times when the route is declared,
records the SQL that Django writes, and then serves requests from the recorded
statement. It does this only for a query that runs nothing but Django's own
code, in ways that the tests compare with Django. Any other route stays an ordinary Django-Bolt route.

## The rule that everything follows

> A request gets the same status, the same content type and the same bytes
> from every tier.

quickset never trades correctness for speed. Each check below exists because,
without it, some request would get a different answer.

## Tiers

A route is served by the highest tier that it is eligible for.

| Tier | Who builds the SQL | Who runs it | Who writes the JSON | Python for each request |
| --- | --- | --- | --- | --- |
| `orm` | Django, each request | Django | Django-Bolt (msgspec) | yes |
| `plan` | captured once | a connection of Django, on a thread or on Bolt's event loop | Django-Bolt (msgspec) | yes, but no ORM |
| `native` | captured once | the Rust executor | the Rust executor | none |

- **`orm`** is the fallback. For a list route it is the function itself,
  registered with `BoltAPI.get`, so it is exactly what the project had before.
- **`plan`** changes one thing: where the rows come from. They then go through
  the same Django-Bolt code as on the `orm` tier (validation against the response
  type, JSON encoding), so authentication, guards, the access log, the OpenAPI
  document and error formatting are all untouched.
- **`native`** uses a Django-Bolt native route. Django-Bolt gives such a route no
  authentication, guards, rate limits, access log or OpenAPI entry, so this tier
  is opt-in and has many checks.

The default ceiling is `plan`. A project asks for `native` explicitly, for one
route or for all.

## Declaring a route

```python
from django_bolt import BoltAPI
from quickset import Quickset

api = BoltAPI()
quickset = Quickset(api)                      # ceiling: the QUICKSET["TIER"] setting, "plan"


@quickset.get("/articles")
async def list_articles(min_score: int = 0) -> list[ArticleOut]:
    return Article.objects.filter(published=True, score__gte=min_score).order_by("id")


@quickset.get("/articles/{article_id}", tier="native", require="plan")
async def get_article(article_id: int) -> ArticleOut:
    return Article.objects.filter(id=article_id)
```

- `list[Struct]` returns the rows. `Struct` returns the first row, or 404.
- `tier=` is the highest tier the route may use. `require=` is the lowest tier it
  must reach: declaring the route raises `TierRequirementError` otherwise, so a
  route that must be fast cannot fall back unnoticed.
- Other keyword arguments go to `BoltAPI.get` (`auth`, `guards`, `tags`, ...).

`python manage.py quickset check` lists each route, its tier and the reason it is
not on the next one. `--fail-under plan` makes it fail a CI build.

## Capture (`capture.py`)

Nothing parses SQL or guesses what a lookup does. The function runs with sample
values, Django compiles each QuerySet, and the compiled statements are compared.

1. **Two runs with different samples.** A placeholder that holds the sample of
   one parameter in both runs is where that parameter is bound. A placeholder
   that holds the same value in both runs is a constant. Anything else is a value
   that Django derived (`icontains` wraps the text in `%`), and the route is not
   eligible.
2. **Django's own wrappers are kept.** With psycopg 3, Django binds an `int` for
   an integer column as `Int4(value)`. The plan records the wrapper and applies it
   to the request value, so it binds what Django would bind.
3. **Each run has a different active time zone.** Django writes the name of the
   active time zone into a `__date` lookup on a datetime. Such a statement differs
   between the runs, and the route is not eligible.
4. **The samples are the values that Django treats in a way of its own.** A run
   only shows what Django does with the values of that run. For an `int` the
   samples are both ends of every range (see below). A sample string has the
   LIKE wildcards and the backslash, both quotes, white space at both ends, both
   cases of a letter and an accented letter: on SQLite `iexact` is a LIKE, and
   Django escapes `%`, `_` and `\` in the value, which a plain sample comes
   through unchanged. The two samples of a string differ in length and at every
   index, so a value made from a part of the string cannot pass for a constant.
   One more run has every string empty: Oracle reads the empty string as NULL,
   and Django then writes `IS NULL`.

This is sampling, and sampling is not a proof. It shows that the statement is
the same for the values that were tried. The two checks below, of the source
and of the code that runs, are what keep the set of things that can happen small
enough for that to be worth something.

### Why a route can have several statements (`plan.py`)

Django does not always write the same text for one QuerySet:

- `filter(active=True)` compiles to `WHERE active`, and `False` to
  `WHERE NOT active`.
- An `int` outside the range of its column changes the query. For
  `score >= 3000000000` on an `integer` column, Django knows no row matches and
  sends **no query**. For `score >= -3000000000` it drops the condition.

A fixed statement would get these wrong, and the second case differs in a way
that matters: `score >= $1` excludes NULL rows, the dropped condition does not.

So a plan holds one statement for each **case**. An **axis** splits the values of
one parameter into ranges: a `bool` has two, and an `int` is split at the limits
of the integer column types (−2⁶³, −2³¹, −2¹⁵, 0, 2¹⁵, 2³¹, 2⁶³). quickset traces
each range, merges neighbours that give the same statement, and stores the
product of what is left. `list_articles` above has three cases: no condition, the
bound statement, and "empty, no query". A route is refused above
`QUICKSET["MAX_CASES"]` (64).

## Purity (`purity.py`)

Sample runs show what the function does for the samples. They cannot show that a
value read from somewhere else is frozen:

```python
Article.objects.filter(day=date.today())          # the day of the capture, for ever
Article.objects.filter(tenant=current_tenant())   # the tenant of the capture, for every request
Article.published.all()                           # a custom manager can hide either of them
```

Each of these would return wrong rows with no error. The second one leaks data
between tenants. So the function body is read as source (as Django-Bolt reads a
handler for its own analysis) and only this is allowed:

- assign to a name, and return;
- call Django ORM code: a model through a stock `Manager`, lazy QuerySet methods,
  and the classes of `django.db.models` and `django.contrib.postgres` (`Q`, `F`,
  `Count`, `Now`, ...);
- use a parameter as a value: an argument of the ORM, or an operand of an ORM
  expression such as `F("score") + step`;
- read a constant of a plain immutable type that belongs to a module, a class or
  the settings, or a module-level `Q` or expression that holds only such values.

An attribute of any other object is refused: `connection.tenant` and an attribute
of a `threading.local` are plain text to look at, and request state.

A parameter may go to a QuerySet method, to `Q`, `Value`, `When` or `SearchQuery`,
or stand beside `F()`. Tests compare those with Django. No other expression may
take one: `KeyTextTransform(key, "data")` binds the number 0 for the key `"0"`,
because PostgreSQL reads it as an index, and no sample shows that.

Branches, loops, comparisons, f-strings, `await`, calls of anything else, custom
managers and custom QuerySet classes are refused. For a time filter the answer is
`Now()`, which the database evaluates for each query.

Python arithmetic on a parameter is refused too (`score % 7`, `-score`,
`date(year, 1, 1)`). Django must be given the parameter itself. Otherwise two
samples can give the same result (`0 % 7` and `32767 % 7` are both 0), and the
value would pass for a constant. And only lazy QuerySet methods are accepted:
`in_bulk()`, `prefetch_related()`, `iterator()`, `count()` and `get()` send
queries of their own, so one recorded statement cannot stand for them.

## The code that runs (`watch.py`)

The source of the function does not show everything. `filter(phone=q)` is pure
to read, and it runs `get_prep_value` of the field and `as_sql` of the lookup.
When those belong to the project or to a package, sampling is no help:

- `PhoneNumberField` of django-phonenumber-field keeps text that is not a phone
  number. A sample string is not one, so it came out unchanged, and the plan
  bound every number unchanged too. Django would have normalised it.
- A lookup that compares with the current tenant writes the same value in both
  runs: the tenant of the capture. It passed for a constant.

Versions up to 0.2.0 accepted both. Adding a sample for each such case has no
end, as Jacob Walls pointed out on the Django Forum. So quickset does not try to
know what other code does. It watches each sample run with a profiler
(`sys.setprofile`), and refuses the route when:

- a Python function runs that is not part of Django, the database driver or the
  standard library (`unchecked-code`). This finds fields, lookups, transforms,
  expressions, a default ordering, a decorator around the function, and a
  patched method of Django, wherever it is called from;
- a field, lookup or expression in the query has a method that a profiler can
  miss, such as one behind `lru_cache` or one written in C;
- a lazy value is evaluated (`lazy-value`). It can call a function written in C,
  such as `ContextVar.get`, which looks the same whoever wrote the call;
- Django reads the active language (`language`);
- a lookup is not in `CHECKED_LOOKUPS` (`unchecked-lookup`).

What counts is the code that runs, not the class. A field that only changes
`pre_save` or a form widget is accepted. What runs while a connection opens or a
module is imported is not counted, because it writes no SQL of the query.

`CHECKED_LOOKUPS` is short, and `tests/test_lookups.py` is why each name is on
it: every lookup of each field in the model `EveryField` is captured, and each plan is compared
with what Django compiles for about a hundred values that the capture never saw,
on PostgreSQL and on SQLite. Lookups of `django.contrib.postgres` other than
full-text search, and all of GeoDjango, are not on it yet.

Limits of this check:

- It trusts Django's own code, in the versions that the tests run on. A branch
  in Django for one kind of value, which neither the samples nor the tests have,
  would be missed. The JSON key above was one.
- It sees Python code. A function written in C that Django calls is not seen,
  except through a lazy value or as a method of a field, lookup or expression.
- It sees the code that runs for the samples, not code that runs for other
  values only.
- A module constant that the program changes while it runs is frozen.

So this is a set of checks and tests, and not a proof.

The two checks together are the trust boundary of quickset. It is deliberately
narrow.

## What the plan tier does for a request (`tiers.py`)

```text
Bolt binds the parameters -> pick the case -> run the statement on a connection of Django
    -> Django's converters, if a column has one -> rows keyed by the wire names -> Bolt validates and encodes
```

- The handler has the name, parameters and response type of the function, so
  Bolt binds requests and writes OpenAPI exactly as before.
- A column that Django converts in Python (a `JSONField`, an integer annotation)
  gets the same converter that the SQL compiler would apply.

The statement runs in one of two ways:

- **On a thread** (every Django-Bolt). The handler is a `def` that uses
  `connections[alias].cursor()`, so Django's instrumentation, transactions and
  test database all apply. Bolt runs it on its ORM thread pool.
- **On Django-Bolt's event loop**, when the project sets
  `BOLT_ASYNC_ORM_ON_LOOP = True` (Django-Bolt 0.14.0 or later). The handler is `async` and
  sends the statement with `django_bolt.async_orm.fetch`, the function that
  Django-Bolt uses for its own fixed statements, such as loading the user of a
  request. Rust sends the query on a pipelined connection that Django opened,
  and no thread waits for the database. When the loop cannot run a read,
  `fetch` says so and the handler uses a thread, as Django-Bolt does for its
  own QuerySets.

The second way is much faster (see [BENCHMARKS.md](BENCHMARKS.md)). On a
10-row route a request costs 181 µs of server CPU, where plain Django-Bolt uses
954 µs and the native tier 115 µs. It keeps authentication, guards, the access
log and OpenAPI.

## What the native tier does (`native.py`, `native/`)

`quickset_native` is one prebuilt Rust extension module. It contains no code for
any particular route: Python writes a JSON specification of the route, and
`make_handler` returns a handler for `BoltAPI.native_route`. A user needs no Rust.

For a request, with no Python:

```text
read path and query as Bolt does -> pick the case -> bind -> tokio-postgres on its own pool
    -> write JSON as msgspec does -> respond
```

The package and the executor are installed separately, so each carries the number
of the specification format (`SPEC_VERSION`). When the numbers differ, no route
becomes native, and `quickset check` says which versions are installed.

A route becomes native only when all of these hold. Each one is a `Reason` code
that `quickset check` prints.

| Check | Why |
| --- | --- |
| The route has no authentication, guards, per-route middleware, error formatter or other status code. Only the default `AllowAny` guard is accepted. | Django-Bolt does not run them for a native route. |
| The API has no middleware. | Same. |
| PostgreSQL, a host name, no `sslmode`, role or isolation level, time zone UTC. | The executor opens its own connections and must give them Django's session. TLS is not built yet. |
| No `connection_created` receiver outside Django and Django-Bolt. | A receiver can set a search path or a role (django-tenants does). |
| PostgreSQL **describes** each statement: the type of each `$n` and of each column. | The executor sends and reads binary values, so it must know every type before the first request. |
| The range of each `int` parameter fits the type PostgreSQL expects. | A value that does not fit cannot be sent. Out-of-range values are other cases already. |
| Every column is an integer, text, bool, `timestamptz`, `date` or `uuid`, and its Struct field has exactly that type (`T | None` for a nullable column or an annotation). | Bolt validates rows against the Struct. With another type a row could fail there, and the executor does not reproduce that error. |
| The Struct has no `omit_defaults`, `array_like` or tag. | msgspec would write other JSON. |

The executor mirrors three pieces of Django-Bolt, at the pinned commit:

- **Request parsing** (`params.rs`): query decoding (`+`, `%XX`, invalid UTF-8),
  last value wins, the length limit on every value, `int` and `bool` parsing, and
  the text of each 422.
- **JSON** (`json.rs`): msgspec's string escapes, `YYYY-MM-DDTHH:MM:SS[.ffffff]Z`,
  padded years, lower-case UUIDs.
- **Errors**: 404 and 500 bodies. A date outside the years 1 to 9999, or a column
  type that changed since startup, is a 500, as psycopg would raise.

The runtime and the pools start on the first request, never at import, because
`runbolt --processes N` forks after import.

## Known differences

These are real, and `quickset check` prints the first one whenever a route is native.

- A **native route** is not in Django-Bolt's access log or OpenAPI document. This
  is how native routes work in Django-Bolt today (see PLAN.md, "Asked upstream").
- With `DEBUG = True`, an unhandled error on a Python tier is Django's HTML debug
  page. A native route answers the JSON 500.
- When **two** values of one request are invalid, Django-Bolt reports one of
  them, and which one changes between processes. The native tier always reports
  the first parameter of the function.
- A plan is fixed at startup, from the model fields of that process. After a
  **migration** under a running server, the process answers as an old Django
  process would: its plan keeps the ranges of the old field. The native tier
  prepares a stale statement again (PostgreSQL says "cached plan must not
  change result type"), reads an integer column at its new width, and sends a
  parameter in the column's new type when the value fits. A change to a type
  that the response cannot hold answers 500, as Django-Bolt does. If a pooler
  still gives the stale statement after it is prepared again (PgBouncer keeps
  one server-side statement for each query text), that statement is sent
  unnamed until a restart, and the log says so.
- **Behind a pooler in transaction mode**, a named statement can be missing
  on the next server connection, or another process's statement can carry its
  name. The executor sends unnamed statements (parse, bind and execute in one
  message) when `QUICKSET["NATIVE_PREPARED_STATEMENTS"]` is False, or, when it
  is not set, when the database has `DISABLE_SERVER_SIDE_CURSORS`, which
  Django's documentation asks for behind such a pooler. A PgBouncer that keeps
  prepared statements (`max_prepared_statements`, 1.21 or later) works with
  either. The check at startup describes each statement as the unnamed
  statement inside a transaction that it rolls back, so it works through any
  of them. CI runs every tier through PgBouncer 1.25 both ways.
- django-bolt **0.13.0** answers 500 for a QuerySet whose Struct renames a field
  (`rename="camel"`). From 0.14.0 it returns the rows. The plan tier returns
  the rows on both.

## Layout

```text
src/quickset/
    api.py            Quickset: declare a route, pick its tier, register it
    params.py         the request parameters, from the function signature
    shape.py          the response type: which Struct, one row or many
    purity.py         may this function be captured at all?
    watch.py          which code ran while Django compiled it?
    capture.py        run it with samples, compare what Django compiled
    plan.py           Statement, Axis, Plan: the captured result
    querysets.py      how every tier calls the function and reads its QuerySet
    tiers.py          the Bolt handler of the orm and plan tiers
    native.py         checks for the native tier, and the route specification
    bolt_compat.py    everything that reads Django-Bolt internals
    conf.py           the QUICKSET setting
    management/commands/quickset.py     manage.py quickset check
native/src/
    lib.rs            make_handler, and call() for tests without a server
    route.rs          one route: parse, pick the case, run, write
    params.rs         request parsing, as Django-Bolt does it
    json.rs           JSON, as msgspec writes it
    db.rs             the Tokio runtime and the pools
    spec.rs           the route specification
```
