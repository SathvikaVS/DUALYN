import uuid
from django.conf import settings
from django.db import models


class Application(models.Model):
    STATUS_SUBMITTED = 'submitted'
    STATUS_REVIEWING = 'reviewing'
    STATUS_SHORTLISTED = 'shortlisted'
    STATUS_ACCEPTED = 'accepted'
    STATUS_DECLINED = 'declined'
    STATUS_WITHDRAWN = 'withdrawn'

    STATUS_CHOICES = [
        (STATUS_SUBMITTED, 'Submitted'),
        (STATUS_REVIEWING, 'Reviewing'),
        (STATUS_SHORTLISTED, 'Shortlisted'),
        (STATUS_ACCEPTED, 'Accepted'),
        (STATUS_DECLINED, 'Declined'),
        (STATUS_WITHDRAWN, 'Withdrawn'),
    ]

    EMPLOYER_STATUSES = (
        STATUS_REVIEWING,
        STATUS_SHORTLISTED,
        STATUS_ACCEPTED,
        STATUS_DECLINED,
    )
    EMPLOYER_STATUS_CHOICES = [
        (STATUS_REVIEWING, 'Reviewing'),
        (STATUS_SHORTLISTED, 'Shortlisted'),
        (STATUS_ACCEPTED, 'Accepted'),
        (STATUS_DECLINED, 'Declined'),
    ]
    WITHDRAWABLE_STATUSES = (
        STATUS_SUBMITTED,
        STATUS_REVIEWING,
        STATUS_SHORTLISTED,
        STATUS_ACCEPTED,
    )

    reference = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
        db_index=True,
    )
    vacancy = models.ForeignKey(
        'vacancies.Vacancy',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='applications',
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='applications',
    )
    vacancy_title = models.CharField(max_length=150)
    organization = models.CharField(max_length=150)
    applicant_name = models.CharField(max_length=120)
    contact_email = models.EmailField()
    cover_note = models.TextField(max_length=1500)
    resume = models.ForeignKey(
        'resumes.Resume',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='applications',
    )
    share_match = models.BooleanField(default=False)
    match_score = models.FloatField(null=True, blank=True)
    match_checked_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_SUBMITTED,
    )
    applied_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    status_changed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-applied_at', '-pk']
        constraints = [
            models.UniqueConstraint(
                fields=['vacancy', 'student'],
                name='unique_vacancy_student_application',
            ),
        ]

    @property
    def can_withdraw(self) -> bool:
        return self.status in self.WITHDRAWABLE_STATUSES

    def __str__(self):
        return f'{self.vacancy_title} ({self.get_status_display()})'
