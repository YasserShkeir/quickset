"""The models of the test project.

`Article` has one column of each kind that matters to quickset: the kinds the
native executor reads, and the kinds that keep a route on a lower tier.
"""

from django.db import models


class Author(models.Model):
    name = models.CharField(max_length=100)

    class Meta:
        app_label = "project"


class Article(models.Model):
    # Read by every tier.
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=80, unique=True)
    body = models.TextField()
    score = models.IntegerField(default=0)
    views = models.PositiveIntegerField(default=0)
    rank = models.SmallIntegerField(null=True)
    published = models.BooleanField(default=False)
    created_at = models.DateTimeField()
    published_on = models.DateField(null=True)
    token = models.UUIDField()
    author = models.ForeignKey(Author, null=True, on_delete=models.CASCADE, related_name="articles")
    # Read by the plan tier, and not by the native executor yet.
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    rating = models.FloatField(null=True)
    # Django converts this column in Python, so a plan does not read it.
    extra = models.JSONField(default=dict)

    class Meta:
        app_label = "project"


class RecentManager(models.Manager):
    """A custom manager. quickset cannot see what it adds, so it captures no plan."""

    def get_queryset(self):
        return super().get_queryset().filter(score__gte=0)


class Note(models.Model):
    text = models.CharField(max_length=200)
    score = models.IntegerField(default=0)

    objects = models.Manager()
    recent = RecentManager()

    class Meta:
        app_label = "project"
