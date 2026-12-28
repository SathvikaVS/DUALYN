from django.conf import settings
from django.core.validators import URLValidator
from django.db import models
from django.urls import reverse
from django.utils.text import slugify

User = settings.AUTH_USER_MODEL

# Only normal web links. ftp:, javascript: and similar are refused.
http_only = URLValidator(schemes=["http", "https"])


def _unique_slug(model, text, max_len, pk):
    base = slugify(text)[: max_len - 6] or "item"
    slug, n = base, 2
    while model.objects.filter(slug=slug).exclude(pk=pk).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


class TargetRole(models.Model):
    """A job role a resource helps with, for example "backend developer"."""

    name = models.CharField(max_length=60, unique=True)
    slug = models.SlugField(max_length=70, unique=True, blank=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _unique_slug(TargetRole, self.name, 70, self.pk)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Resource(models.Model):
    class Type(models.TextChoices):
        COURSE = "course", "Free course"
        GUIDE = "guide", "Guide or article"
        VIDEO = "video", "Video"
        TEMPLATE = "template", "Template or toolkit"
        PROJECT = "project", "Project idea"
        INTERNSHIP = "internship", "Internship help"
        TOOL = "tool", "Tool"
        OTHER = "other", "Other"

    class Level(models.TextChoices):
        BEGINNER = "beginner", "Beginner"
        INTERMEDIATE = "intermediate", "Intermediate"
        ADVANCED = "advanced", "Advanced"

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Not approved"

    provider = models.ForeignKey(User, on_delete=models.CASCADE, related_name="shared_resources")
    provider_name = models.CharField(max_length=120, help_text="Your name or your company, shown to students.")
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    description = models.TextField(max_length=3000)
    resource_type = models.CharField(max_length=20, choices=Type.choices, default=Type.GUIDE)
    url = models.URLField(max_length=500, validators=[http_only], help_text="A free link students can open.")
    level = models.CharField(max_length=15, choices=Level.choices, default=Level.BEGINNER)
    skills = models.ManyToManyField("skills.Skill", related_name="resources")
    roles = models.ManyToManyField(TargetRole, blank=True, related_name="resources")
    estimated_hours = models.PositiveSmallIntegerField(null=True, blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    review_note = models.CharField(max_length=300, blank=True)
    reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)

    open_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "resource_type", "level"])]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _unique_slug(Resource, self.title, 220, self.pk)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("resources:detail", kwargs={"slug": self.slug})

    @property
    def is_approved(self):
        return self.status == self.Status.APPROVED

    def __str__(self):
        return self.title


class ResourceProgress(models.Model):
    """A student's own list: saved, in progress or completed."""

    class State(models.TextChoices):
        SAVED = "saved", "Saved"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="resource_progress")
    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="progress")
    state = models.CharField(max_length=12, choices=State.choices, default=State.SAVED)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [models.UniqueConstraint(fields=["user", "resource"], name="one_progress_per_user_resource")]

    def __str__(self):
        return f"{self.user} - {self.resource} ({self.state})"


class ResourceReport(models.Model):
    """A student says a resource is broken, wrong or not free."""

    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(User, on_delete=models.CASCADE, related_name="resource_reports")
    reason = models.CharField(max_length=300)
    resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["resolved", "-created_at"]
        constraints = [models.UniqueConstraint(fields=["resource", "reporter"], name="one_resource_report_per_user")]

    def __str__(self):
        return f"Report on {self.resource}"