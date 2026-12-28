"""Adapters between the resource library and DUALYN's existing app models."""
from dataclasses import dataclass, field

from django.apps import apps

SKILL_MODEL = ("skills", "Skill")
SKILL_NAME_FIELD = "name"
LEVELS = ("beginner", "intermediate", "advanced")


@dataclass
class StudentContext:
    has_profile: bool = False
    owned_skill_ids: set = field(default_factory=set)
    gap_skill_ids: set = field(default_factory=set)
    roles: list = field(default_factory=list)
    level: str = ""


def get_skill_model():
    return apps.get_model(*SKILL_MODEL)


def get_student_context(user):
    ctx = StudentContext()
    declared = getattr(user, "declared_skills", None)
    if declared is not None:
        ctx.owned_skill_ids = set(declared.values_list("skill_id", flat=True))

    latest = user.analyses.prefetch_related("gaps").first()
    if latest is None:
        return ctx

    ctx.has_profile = True
    ctx.roles = [latest.job_role.title]
    gap_statuses = {"missing", "not_assessed", "mentioned", "needs_improvement"}
    for gap in latest.gaps.all():
        if gap.status in gap_statuses:
            ctx.gap_skill_ids.add(gap.skill_id)
        elif gap.status in {"covered", "demonstrated"}:
            ctx.owned_skill_ids.add(gap.skill_id)
        required_level = (gap.required_level or "").strip().lower()
        if required_level in LEVELS and not ctx.level:
            ctx.level = required_level
    return ctx


def is_collaborator(user):
    """Who may share resources: collaborators and staff."""
    if not user.is_authenticated:
        return False
    if user.is_staff or user.is_superuser:
        return True
    profile = getattr(user, "collaborator_profile", None)
    if profile is not None and profile.status == "approved":
        return True
    role_profile = getattr(user, "role_profile", None)
    if role_profile is not None and role_profile.is_collaborator and role_profile.is_verified:
        return True
    return user.groups.filter(name="Collaborator").exists()


def get_provider_name(user):
    """Default name shown as the provider of a resource."""
    profile = getattr(user, "collaborator_profile", None)
    if profile is not None and profile.status == "approved":
        return profile.organization
    role_profile = getattr(user, "role_profile", None)
    if role_profile is not None and role_profile.organization:
        return role_profile.organization
    return user.get_full_name() or user.get_username()