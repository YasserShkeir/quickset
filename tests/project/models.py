"""The models of the test project.

`Article` has one column of each kind that matters to quickset: the kinds the
native executor reads, and the kinds that keep a route on a lower tier.
"""

from django.contrib.postgres.fields import ArrayField, HStoreField, IntegerRangeField
from django.db import models
from django.db.models.functions import Lower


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


class EveryField(models.Model):
    """One field of each kind that Django has. Its queries are compiled, and never sent."""

    big = models.BigIntegerField()
    small = models.SmallIntegerField()
    integer = models.IntegerField()
    positive = models.PositiveIntegerField()
    positive_big = models.PositiveBigIntegerField()
    positive_small = models.PositiveSmallIntegerField()
    boolean = models.BooleanField()
    char = models.CharField(max_length=50)
    text = models.TextField()
    slug = models.SlugField()
    email = models.EmailField()
    url = models.URLField()
    file = models.FileField()
    path = models.FilePathField()
    binary = models.BinaryField()
    date = models.DateField()
    moment = models.DateTimeField()
    time = models.TimeField()
    duration = models.DurationField()
    decimal = models.DecimalField(max_digits=10, decimal_places=2)
    float = models.FloatField()
    ip = models.GenericIPAddressField()
    uuid = models.UUIDField()
    json = models.JSONField()
    array = ArrayField(models.IntegerField())
    array_text = ArrayField(models.CharField(max_length=50))
    hstore = HStoreField()
    range = IntegerRangeField()
    generated = models.GeneratedField(
        expression=Lower("char"), output_field=models.CharField(max_length=50), db_persist=True
    )
    author = models.ForeignKey(Author, on_delete=models.CASCADE, related_name="+")
    # A key that is text, so a relation is also compared with a string.
    parent = models.ForeignKey("self", to_field="slug", on_delete=models.CASCADE, related_name="+")

    class Meta:
        app_label = "project"
        managed = False
