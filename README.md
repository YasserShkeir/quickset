<p align="center">
  <img src="docs/assets/logo.svg" width="96" alt="quickset">
</p>

# quickset

Serve a Django-Bolt read route from SQL that is captured once, on Django's
own connection or from a Rust executor, with the same response as before.

> **Status: a working prototype, not published.** The name is a working name.
> See [docs/PLAN.md](docs/PLAN.md).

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
handler that returns a QuerySet. With `@api.get`, Django builds the QuerySet
and compiles it to SQL again for each request. With `@quickset.get`, that
happens a few times when the server starts, and each request runs the recorded
statement.

quickset does this only when it can show that the response stays the same.
When it cannot, the route is registered as a normal Django-Bolt route, and
quickset says why:

```text
$ python manage.py quickset check
GET /articles                            native  blog.api.list_articles
GET /prices                              plan    blog.api.prices
    not native: the column 'price' is a DecimalField, which the native executor does not read yet
GET /search                              orm     blog.api.search
    not plan: the query uses a value that is computed from a parameter (for example a contains lookup), which a fixed statement cannot reproduce
```

## Three tiers

| Tier | What it does | Needs |
| --- | --- | --- |
| `orm` | Django builds the query for each request. This is plain Django-Bolt. | nothing |
| `plan` | Runs the recorded statement on a connection of Django: on a thread, or on Django-Bolt's event loop when the project sets `BOLT_ASYNC_ORM_ON_LOOP`. Validation, JSON, authentication, logs and OpenAPI are unchanged. | django-bolt 0.13.0 or later; the event loop needs master |
| `native` | Runs the recorded statement from Rust and writes the JSON there. No Python runs for the request. | django-bolt master, PostgreSQL, a public route |

The default is `plan`. `native` is opt-in: `Quickset(api, tier="native")`, or
`tier="native"` on one route. `require="plan"` makes a route fail at startup
instead of falling back.

## Measured

<!-- benchmark:start -->
Requests per second, and the server's CPU time for one request:

| Served by | 10 rows | 100 rows | 1 row by its key |
| --- | ---: | ---: | ---: |
| Django-Bolt | 2,915 (391 µs) | 1,913 (611 µs) | 3,307 (349 µs) |
| Django-Bolt, reads on its event loop | 4,209 (238 µs) | 2,369 (423 µs) | 5,564 (180 µs) |
| quickset, `plan` tier | 5,281 (237 µs) | 2,703 (465 µs) | 6,072 (211 µs) |
| quickset, `plan` tier, reads on the event loop | 14,713 (68 µs) | 3,934 (254 µs) | 23,689 (42 µs) |
| quickset, `native` tier | 55,601 (42 µs) | 23,816 (106 µs) | 67,004 (34 µs) |

<p align="center"><img src="docs/assets/benchmark-list-throughput.svg" width="720" alt="Requests per second on a 10-row route, for each variant"></p>
<!-- benchmark:end -->

One server process, PostgreSQL in a second container, Docker on one laptop.
Every variant returned the same bytes. The full tables, the conditions and how
to read them are in [docs/BENCHMARKS.md](docs/BENCHMARKS.md). Run it yourself
with `make bench`.

## Try it

Everything runs in Docker. Nothing is installed on the host, and no port is published.

```bash
make build     # once: builds the image and compiles django-bolt from source (10 to 15 minutes)
make test      # every test: released django-bolt, its master branch, and master with reads on the event loop
make bench     # the benchmark
```

See [docs/TESTING.md](docs/TESTING.md).

## What a route must be

A route reaches the `plan` tier when:

- its parameters are plain `int`, `str` or `bool`, from the path or the query;
- its response is `list[Struct]` or `Struct`, with no nested Struct;
- its function only builds a QuerySet from its parameters: no branch, no clock,
  no request state, no custom manager (see "Purity" in [docs/DESIGN.md](docs/DESIGN.md));
- the SQL does not depend on a value in a way quickset cannot reproduce
  (`icontains`, a slice with a parameter, a `__date` lookup).

It reaches the `native` tier when, in addition, it has no authentication or
guards, its columns are integers, text, bools, `timestamptz`, `date` or `uuid`,
and PostgreSQL has described every statement. The full list is in
[docs/DESIGN.md](docs/DESIGN.md).

## Documents

- [docs/DESIGN.md](docs/DESIGN.md): how it works and why
- [docs/PLAN.md](docs/PLAN.md): what is done, what is next, what is decided
- [docs/TESTING.md](docs/TESTING.md): the test environment and what is tested
- [docs/FINDINGS.md](docs/FINDINGS.md): the facts it rests on, with sources
- [docs/BENCHMARKS.md](docs/BENCHMARKS.md): the measurements

## Licence

MIT. quickset is not affiliated with Django-Bolt or with Django.
