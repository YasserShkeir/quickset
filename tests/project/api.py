"""A small API module, as a project would have. `manage.py quickset check` loads it."""

from django_bolt import BoltAPI

from quickset import Quickset
from tests.routes import list_articles, money, search

api = BoltAPI()
quickset = Quickset(api, tier="native")

quickset.get("/check/articles")(list_articles)
quickset.get("/check/money")(money)
quickset.get("/check/search")(search)
