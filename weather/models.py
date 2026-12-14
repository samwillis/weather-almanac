import uuid

from django.db import models


class Report(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cache_key = models.CharField(max_length=64, unique=True)
    location = models.JSONField()
    summary = models.JSONField()
    object_prefix = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)


class SavedReport(models.Model):
    session_key = models.CharField(max_length=40)
    report = models.ForeignKey(Report, on_delete=models.CASCADE)
    saved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["session_key", "report"], name="unique_saved_report")]


class Briefing(models.Model):
    report = models.ForeignKey(Report, on_delete=models.CASCADE)
    session_key = models.CharField(max_length=40)
    text = models.TextField(blank=True)
    model = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, default="pending")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["report", "session_key"], name="unique_briefing")]
