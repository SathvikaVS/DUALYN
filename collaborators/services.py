from django.db import transaction
from django.utils import timezone

from accounts.models import UserRole
from .models import CollaboratorProfile


@transaction.atomic
def approve_profile(profile: CollaboratorProfile) -> CollaboratorProfile:
    """Approve a collaborator profile and sync the user's UserRole without downgrading ADMIN."""
    profile.status = CollaboratorProfile.STATUS_APPROVED
    profile.approved_at = timezone.now()
    profile.save(update_fields=['status', 'approved_at', 'updated_at'])

    user_role, _ = UserRole.objects.get_or_create(user=profile.user)
    if user_role.role != UserRole.ADMIN:
        user_role.role = profile.collaborator_type
    user_role.organization = profile.organization
    user_role.is_verified = True
    user_role.save(update_fields=['role', 'organization', 'is_verified'])
    return profile


@transaction.atomic
def reject_profile(profile: CollaboratorProfile) -> CollaboratorProfile:
    """Reject a collaborator profile and revert COMPANY/PROFESSOR role to unverified STUDENT."""
    profile.status = CollaboratorProfile.STATUS_REJECTED
    profile.save(update_fields=['status', 'updated_at'])

    user_role = UserRole.objects.filter(user=profile.user).first()
    if user_role and user_role.role in (UserRole.COMPANY, UserRole.PROFESSOR):
        user_role.role = UserRole.STUDENT
        user_role.is_verified = False
        user_role.save(update_fields=['role', 'is_verified'])
    return profile


@transaction.atomic
def reopen_rejected_profile(profile: CollaboratorProfile) -> CollaboratorProfile:
    """Move a rejected collaborator profile back to pending review after an owner edit."""
    if profile.status == CollaboratorProfile.STATUS_REJECTED:
        profile.status = CollaboratorProfile.STATUS_PENDING
        profile.save(update_fields=['status', 'updated_at'])
    return profile
