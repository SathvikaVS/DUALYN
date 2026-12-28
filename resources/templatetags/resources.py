from django import template
from django.db.models import Count, Q

from resources import integrations
from resources.models import Resource

register = template.Library()


@register.inclusion_tag("resources/_skill_resources.html")
def skill_resources(skill_items, limit=4):
    """Free resources for the top skills of a job search.

    Use it on the analytics page: {% skill_resources data.skills %}
    `skill_items` is the list of {"label": "Python", ...} rows from build_analytics().
    """
    names = [item["label"] for item in (skill_items or [])[:5]]
    resources = []
    if names:
        lookup = {f"skills__{integrations.SKILL_NAME_FIELD}__in": names}
        resources = list(
            Resource.objects.filter(status=Resource.Status.APPROVED, **lookup)
            .annotate(match=Count("skills", filter=Q(**lookup), distinct=True))
            .order_by("-match", "-open_count", "-created_at")
            .prefetch_related("skills")[:limit]
        )
    return {"resources": resources}