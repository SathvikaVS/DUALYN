import datetime
from typing import Optional

from django.utils import timezone

from .models import Application

MAX_APPLICATIONS_PER_24H = 15


def eligibility_problem(user, vacancy) -> Optional[str]:
    """Return a user-facing error message if user cannot apply to vacancy, else None."""
    if vacancy.collaborator.user_id == user.pk:
        return 'You cannot apply to your own vacancy.'

    if not vacancy.accepts_applications:
        return 'This vacancy does not accept applications on DUALYN.'

    existing = Application.objects.filter(vacancy=vacancy, student=user).first()
    if existing and existing.status != Application.STATUS_WITHDRAWN:
        return 'You have already applied to this vacancy.'

    cutoff = timezone.now() - datetime.timedelta(hours=24)
    recent_count = Application.objects.filter(
        student=user,
        applied_at__gte=cutoff,
    ).count()
    if recent_count >= MAX_APPLICATIONS_PER_24H:
        return f'You have reached the limit of {MAX_APPLICATIONS_PER_24H} applications in 24 hours.'

    return None
