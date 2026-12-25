import secrets
from django.conf import settings
from django.core.validators import URLValidator
from django.db import models
from django.utils.text import slugify

from accounts.models import UserRole

http_https_url_validator = URLValidator(schemes=['http', 'https'])
web_url_validator = http_https_url_validator


class CollaboratorProfileQuerySet(models.QuerySet):
    def public(self):
        return self.filter(
            status=self.model.STATUS_APPROVED,
            is_public=True,
        )


class CollaboratorProfile(models.Model):
    TYPE_COMPANY = UserRole.COMPANY
    TYPE_PROFESSOR = UserRole.PROFESSOR
    TYPE_CHOICES = [
        (TYPE_COMPANY, 'Company / employer'),
        (TYPE_PROFESSOR, 'Professor / researcher'),
    ]

    STATUS_PENDING = 'pending'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending review'),
        (STATUS_APPROVED, 'Approved'),
        (STATUS_REJECTED, 'Rejected'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='collaborator_profile',
    )
    collaborator_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    organization = models.CharField(max_length=150)
    display_name = models.CharField(max_length=100)
    headline = models.CharField(max_length=160)
    about = models.TextField(max_length=2000, blank=True)
    website = models.URLField(blank=True, validators=[http_https_url_validator])
    location = models.CharField(max_length=100, blank=True)
    focus_skills = models.ManyToManyField(
        'skills.Skill',
        blank=True,
        related_name='collaborator_profiles',
    )
    slug = models.SlugField(max_length=80, unique=True, editable=False)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
    )
    is_public = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    objects = CollaboratorProfileQuerySet.as_manager()

    class Meta:
        ordering = ['-approved_at', '-created_at', 'pk']

    def _generate_unique_slug(self) -> str:
        base = slugify(self.organization)[:60] or 'collaborator'
        candidate = f'{base}-{secrets.token_hex(3)}'
        while CollaboratorProfile.objects.filter(slug=candidate).exists():
            candidate = f'{base}-{secrets.token_hex(3)}'
        return candidate

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._generate_unique_slug()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.display_name} — {self.organization} ({self.get_status_display()})'
