from django.db import models


class Article(models.Model):
    title = models.CharField(max_length=200)
    score = models.IntegerField()
    published = models.BooleanField(default=False)
    created_at = models.DateTimeField()

    def __str__(self) -> str:
        return self.title
