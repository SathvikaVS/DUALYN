import secrets
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from collaborators.models import CollaboratorProfile, web_url_validator


class VacancyQuerySet(models.QuerySet):
    def public(self):
        today = timezone.localdate()
        return self.filter(
            status=self.model.STATUS_OPEN,
            admin_hidden=False,
            collaborator__status=CollaboratorProfile.STATUS_APPROVED,
        ).filter(
            Q(deadline__isnull=True) | Q(deadline__gte=today)
        )


class Vacancy(models.Model):
    EMPLOYMENT_INTERNSHIP = 'internship'
    EMPLOYMENT_FULL_TIME = 'full_time'
    EMPLOYMENT_PART_TIME = 'part_time'
    EMPLOYMENT_CONTRACT = 'contract'
    EMPLOYMENT_RESEARCH = 'research'
    EMPLOYMENT_CHOICES = [
        (EMPLOYMENT_INTERNSHIP, 'Internship'),
        (EMPLOYMENT_FULL_TIME, 'Full-time'),
        (EMPLOYMENT_PART_TIME, 'Part-time'),
        (EMPLOYMENT_CONTRACT, 'Contract'),
        (EMPLOYMENT_RESEARCH, 'Research'),
    ]

    MODE_ONSITE = 'onsite'
    MODE_HYBRID = 'hybrid'
    MODE_REMOTE = 'remote'
    WORK_MODE_CHOICES = [
        (MODE_ONSITE, 'On-site'),
        (MODE_HYBRID, 'Hybrid'),
        (MODE_REMOTE, 'Remote'),
    ]

    LEVEL_FRESHER = 'fresher'
    LEVEL_JUNIOR = 'junior'
    LEVEL_MID = 'mid'
    EXPERIENCE_CHOICES = [
        (LEVEL_FRESHER, 'Fresher / Entry'),
        (LEVEL_JUNIOR, 'Junior'),
        (LEVEL_MID, 'Mid-level'),
    ]

    STATUS_DRAFT = 'draft'
    STATUS_OPEN = 'open'
    STATUS_CLOSED = 'closed'
    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Draft'),
        (STATUS_OPEN, 'Open'),
        (STATUS_CLOSED, 'Closed'),
    ]

    collaborator = models.ForeignKey(
        CollaboratorProfile,
        on_delete=models.CASCADE,
        related_name='vacancies',
    )
    title = models.CharField(max_length=150)
    job_role = models.ForeignKey(
        'jobs.JobRole',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='vacancies',
    )
    employment_type = models.CharField(max_length=20, choices=EMPLOYMENT_CHOICES)
    work_mode = models.CharField(max_length=20, choices=WORK_MODE_CHOICES)
    experience_level = models.CharField(max_length=20, choices=EXPERIENCE_CHOICES)
    location = models.CharField(max_length=100, blank=True)
    compensation = models.CharField(max_length=100, blank=True)
    description = models.TextField(max_length=5000)
    requirements = models.TextField(max_length=3000, blank=True)
    apply_url = models.URLField(blank=True, validators=[web_url_validator])
    accepts_applications = models.BooleanField(default=False)
    deadline = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
    )
    admin_hidden = models.BooleanField(default=False)
    slug = models.SlugField(max_length=80, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True)

    objects = VacancyQuerySet.as_manager()

    class Meta:
        verbose_name_plural = 'vacancies'
        ordering = ['-published_at', '-created_at', '-pk']

    def _generate_unique_slug(self) -> str:
        base = slugify(self.title)[:60] or 'vacancy'
        candidate = f'{base}-{secrets.token_hex(3)}'
        while Vacancy.objects.filter(slug=candidate).exists():
            candidate = f'{base}-{secrets.token_hex(3)}'
        return candidate

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._generate_unique_slug()
        if self.status == self.STATUS_OPEN and self.published_at is None:
            self.published_at = timezone.now()
            update_fields = kwargs.get('update_fields')
            if update_fields is not None and 'published_at' not in update_fields:
                kwargs['update_fields'] = list(update_fields) + ['published_at']
        super().save(*args, **kwargs)

    @property
    def is_expired(self) -> bool:
        return bool(self.deadline and self.deadline < timezone.localdate())

    @property
    def is_public(self) -> bool:
        return (
            self.status == self.STATUS_OPEN
            and not self.admin_hidden
            and self.collaborator.status == CollaboratorProfile.STATUS_APPROVED
            and not self.is_expired
        )

    def __str__(self):
        return f'{self.title} ({self.collaborator.organization})'
