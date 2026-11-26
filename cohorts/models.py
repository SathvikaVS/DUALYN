import secrets
from django.conf import settings
from django.db import models

COHORT_CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
COHORT_CODE_LENGTH = 8


def generate_join_code(length: int = COHORT_CODE_LENGTH) -> str:
    """Return a short random uppercase join code avoiding ambiguous characters."""
    return ''.join(secrets.choice(COHORT_CODE_ALPHABET) for _ in range(length))


class Cohort(models.Model):
    """A private professor-led student cohort identified by a unique short join code."""

    professor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='teaching_cohorts',
    )
    name = models.CharField(max_length=150)
    join_code = models.CharField(
        max_length=16,
        unique=True,
        db_index=True,
        default=generate_join_code,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.join_code:
            code = generate_join_code()
            while Cohort.objects.filter(join_code=code).exists():
                code = generate_join_code()
            self.join_code = code
        else:
            self.join_code = self.join_code.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.join_code})"


class CohortMembership(models.Model):
    """Membership linking a student to a cohort, with detail sharing off by default."""

    cohort = models.ForeignKey(
        Cohort,
        on_delete=models.CASCADE,
        related_name='memberships',
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='cohort_memberships',
    )
    share_details = models.BooleanField(default=False)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-joined_at']
        constraints = [
            models.UniqueConstraint(
                fields=['cohort', 'student'],
                name='unique_cohort_student',
            ),
        ]

    def __str__(self):
        return f"{self.student.username} in {self.cohort.name}"
