"""Picks which resources to show a student, and explains why.

Score = 3 per missing skill the resource teaches (up to 3 skills)
      + 4 if it fits the student's job preference
      + 2 if the level matches (1 if one step away)
      - 2 if it is a beginner resource on skills the student already has
Resources the student has completed are left out.
"""
from . import integrations
from .models import Resource, ResourceProgress

MAX_CANDIDATES = 500


def _role_match(resource_roles, preferences):
    for pref in preferences:
        p = pref.lower()
        for role in resource_roles:
            r = role.lower()
            if p in r or r in p:
                return pref
    return None


def _level_points(resource_level, student_level):
    if not student_level:
        return 0
    levels = integrations.LEVELS
    gap = abs(levels.index(resource_level) - levels.index(student_level))
    return {0: 2, 1: 1}.get(gap, 0)


def recommend(user, limit=12):
    """Returns (resources, personalised). Each resource gets .score and .reasons."""
    ctx = integrations.get_student_context(user)
    done = set(
        ResourceProgress.objects.filter(user=user, state=ResourceProgress.State.COMPLETED)
        .values_list("resource_id", flat=True)
    )
    candidates = (
        Resource.objects.filter(status=Resource.Status.APPROVED)
        .exclude(pk__in=done)
        .prefetch_related("skills", "roles")
        .order_by("-created_at")[:MAX_CANDIDATES]
    )

    name_field = integrations.SKILL_NAME_FIELD
    scored = []
    for res in candidates:
        score, reasons = 0, []
        skills = list(res.skills.all())
        skill_ids = {s.pk for s in skills}

        hits = [s for s in skills if s.pk in ctx.gap_skill_ids]
        if hits:
            score += 3 * min(len(hits), 3)
            names = ", ".join(str(getattr(s, name_field)) for s in hits[:3])
            target = f" for {ctx.roles[0]}" if ctx.roles else ""
            reasons.append(f"Teaches {names}, which you are missing{target}")

        matched = _role_match([r.name for r in res.roles.all()], ctx.roles)
        if matched:
            score += 4
            reasons.append(f"Fits your job preference: {matched}")

        points = _level_points(res.level, ctx.level)
        if points and score:
            score += points
            reasons.append("Right level for you" if points == 2 else "Close to your level")

        if skill_ids and skill_ids <= ctx.owned_skill_ids and res.level == Resource.Level.BEGINNER:
            score -= 2

        if score > 0:
            res.score, res.reasons = score, reasons
            scored.append(res)

    if scored:
        scored.sort(key=lambda r: (-r.score, -r.open_count, -r.created_at.timestamp()))
        return scored[:limit], True

    # Nothing personal to go on yet: show the newest approved resources.
    fallback = list(candidates[:limit])
    for res in fallback:
        res.score, res.reasons = 0, ["New from our collaborators"]
    return fallback, False