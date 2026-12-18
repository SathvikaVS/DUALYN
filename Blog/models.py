from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.text import slugify

User = settings.AUTH_USER_MODEL


class Tag(models.Model):
    name = models.CharField(max_length=40, unique=True)
    slug = models.SlugField(max_length=50, unique=True, blank=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:44] or "tag"
            slug, n = base, 2
            while Tag.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{n}"
                n += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Post(models.Model):
    class PostType(models.TextChoices):
        EXPERIENCE = "experience", "Experience"
        INFORMATION = "information", "Information"
        APPLICATION = "application", "Application and interview"
        OPPORTUNITY = "opportunity", "Opportunity"
        DISCUSSION = "discussion", "Discussion"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="blog_posts")
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    post_type = models.CharField(max_length=20, choices=PostType.choices, default=PostType.EXPERIENCE)
    body = models.TextField(max_length=10000)
    tags = models.ManyToManyField(Tag, blank=True, related_name="posts")

    # Used mostly by "Opportunity" and "Application" posts
    company_name = models.CharField(max_length=120, blank=True)
    location = models.CharField(max_length=120, blank=True)
    apply_link = models.URLField(blank=True)
    deadline = models.DateField(null=True, blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PUBLISHED)
    is_pinned = models.BooleanField(default=False, help_text="Staff only: keep at the top of the list.")

    likes = models.ManyToManyField(User, blank=True, related_name="liked_blog_posts")
    bookmarks = models.ManyToManyField(User, blank=True, related_name="bookmarked_blog_posts")
    views_count = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_pinned", "-created_at"]
        indexes = [models.Index(fields=["status", "post_type", "-created_at"])]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.title)[:200] or "post"
            slug, n = base, 2
            while Post.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                suffix = f"-{n}"
                slug = f"{base[:220 - len(suffix)]}{suffix}"
                n += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("blog:post_detail", kwargs={"slug": self.slug})

    @property
    def is_published(self):
        return self.status == self.Status.PUBLISHED

    def __str__(self):
        return self.title


class Comment(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="blog_comments")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="replies")
    body = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.author} on {self.post}"


class Report(models.Model):
    """A user flags a post for the admins to review."""

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(User, on_delete=models.CASCADE, related_name="blog_reports")
    reason = models.CharField(max_length=300)
    resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["resolved", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["post", "reporter"], name="one_report_per_user_per_post")
        ]

    def __str__(self):
        return f"Report on {self.post}"


class SavedJobFilter(models.Model):
    """A set of job filters a user wants to open again with one click."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="saved_job_filters")
    name = models.CharField(max_length=60)
    query_string = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def get_absolute_url(self):
        url = reverse("blog:job_analytics")
        return f"{url}?{self.query_string}" if self.query_string else url

    def __str__(self):
        return self.name