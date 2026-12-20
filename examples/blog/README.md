# The example

A small Django-Bolt project with two routes. quickset serves one from recorded
SQL, and refuses the other. It runs quickset from this checkout, on the
django-bolt that PyPI has.

```bash
cd examples/blog
docker compose up --build
```

The first start builds the image, creates the tables and adds 500 articles.
The server listens on this machine only, at port 8000.

## A route on the plan tier

```python
@quickset.get("/articles")
async def list_articles(min_score: int = 0) -> list[ArticleOut]:
    return Article.objects.filter(published=True, score__gte=min_score).order_by("id")[:20]
```

```text
$ curl "http://127.0.0.1:8000/articles?min_score=95"
[{"id":95,"title":"Article 95","score":95},{"id":97,"title":"Article 97","score":97},...]

$ curl "http://127.0.0.1:8000/articles?min_score=abc"
{"detail":"Query parameter 'min_score': Invalid integer 'abc': expected a whole number such as 42 or -7"}
```

The second answer is Django-Bolt's own: on the plan tier, Django-Bolt still
reads and checks the request.

## A route that quickset refuses

```python
@quickset.get("/search")
async def search(q: str) -> list[ArticleOut]:
    return Article.objects.filter(title__icontains=q).order_by("id")[:20]
```

It answers as before, as an ordinary Django-Bolt route. The command says why:

```text
$ docker compose exec web python manage.py quickset check
GET /articles                            plan    blog.api.list_articles
GET /search                              orm     blog.api.search
    not plan: the query uses a value that is computed from a parameter (for example a contains lookup), which a fixed statement cannot reproduce
```

## The files

- [blog/api.py](blog/api.py): the two routes
- [blog/models.py](blog/models.py): the model
- [config/settings.py](config/settings.py): `quickset` in `INSTALLED_APPS`, and where Django-Bolt finds the API

Stop it with `docker compose down`.
