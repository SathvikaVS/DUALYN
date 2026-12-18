from datetime import timedelta

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist
from django.db.models import Avg, Count, Max, Min, Q
from django.db.models.functions import TruncMonth
from django.http import QueryDict
from django.utils import timezone

JOB_MODEL = ("jobs", "Job")
SKILL_MODEL = ("skills", "Skill")

FIELDS = {
    "title": "title",
    "company": "company",
    "location": "location",
    "job_type": "job_type",           # full time, internship, ...
    "experience": "experience_level",  # fresher, junior, ...
    "salary_min": "salary_min",
    "salary_max": "salary_max",
    "posted": "created_at",           # date the job was posted
    "skills": "skills",               # ManyToMany to the Skill model
    "skill_name": "name",             # name field on the Skill model
    "active": "is_active",            # True while the job is open
}

ALLOWED_KEYS = [
    "keyword", "location", "job_type", "experience_level",
    "skills", "skill_match", "period", "min_salary",
]


def get_job_model():
    return apps.get_model(*JOB_MODEL)  # raises LookupError if missing


def get_skill_model():
    return apps.get_model(*SKILL_MODEL)


def _f(name):
    """Return the real field name for a feature, or None if it is not available."""
    field = FIELDS.get(name)
    if not field:
        return None
    try:
        get_job_model()._meta.get_field(field)
    except FieldDoesNotExist:
        return None
    return field


def distinct_values(name, limit=50):
    """Distinct values of a job field, used to fill the filter drop-downs."""
    field = _f(name)
    if not field:
        return []
    qs = (
        get_job_model().objects.exclude(**{f"{field}__isnull": True}).exclude(**{field: ""})
    )
    return list(qs.order_by(field).values_list(field, flat=True).distinct()[:limit])


def filter_jobs(cleaned):
    """Apply the filters the user picked. `cleaned` is JobFilterForm.cleaned_data."""
    Job = get_job_model()
    qs = Job.objects.all()

    active = _f("active")
    if active:
        qs = qs.filter(**{active: True})

    keyword = cleaned.get("keyword")
    if keyword:
        q = Q()
        for key in ("title", "company"):
            field = _f(key)
            if field:
                q |= Q(**{f"{field}__icontains": keyword})
        if q:
            qs = qs.filter(q)

    for key, form_key in (("location", "location"),):
        field, value = _f(key), cleaned.get(form_key)
        if field and value:
            qs = qs.filter(**{f"{field}__icontains": value})

    for key, form_key in (("job_type", "job_type"), ("experience", "experience_level")):
        field, value = _f(key), cleaned.get(form_key)
        if field and value:
            qs = qs.filter(**{f"{field}__iexact": value})

    period, posted = cleaned.get("period"), _f("posted")
    if period and posted:
        since = timezone.now() - timedelta(days=int(period))
        qs = qs.filter(**{f"{posted}__gte": since})

    min_salary = cleaned.get("min_salary")
    top = _f("salary_max") or _f("salary_min")
    if min_salary and top:
        qs = qs.filter(**{f"{top}__gte": min_salary})

    skills, skill_field = cleaned.get("skills"), _f("skills")
    if skills and skill_field:
        if cleaned.get("skill_match") == "all":
            for skill in skills:  # one filter per skill = job needs every skill
                qs = qs.filter(**{skill_field: skill})
        else:  # any of the chosen skills
            matching = Job.objects.filter(**{f"{skill_field}__in": skills}).values("pk")
            qs = qs.filter(pk__in=matching)
    return qs


def _top(qs, lookup, limit, total):
    rows = (
        qs.exclude(**{f"{lookup}__isnull": True})
        .exclude(**{lookup: ""})
        .values(lookup)
        .annotate(n=Count("id", distinct=True))
        .order_by("-n", lookup)[:limit]
    )
    return [
        {"label": str(r[lookup]), "count": r["n"], "percent": round(r["n"] * 100 / total)}
        for r in rows
    ]


def build_analytics(qs):
    """Turn a filtered job queryset into numbers and chart data."""
    total = qs.count()
    result = {
        "total": total, "salary": None, "skills": [], "companies": [],
        "locations": [], "job_types": [], "levels": [], "trend": [], "insights": [],
    }
    if total == 0:
        return result

    smin, smax = _f("salary_min"), _f("salary_max")
    aggs = {}
    if smin:
        aggs["avg_min"], aggs["lowest"] = Avg(smin), Min(smin)
    if smax:
        aggs["avg_max"], aggs["highest"] = Avg(smax), Max(smax)
    if aggs:
        found = qs.aggregate(**aggs)
        if any(v is not None for v in found.values()):
            result["salary"] = {k: (round(v) if v is not None else None) for k, v in found.items()}

    skill_field = _f("skills")
    if skill_field:
        result["skills"] = _top(qs, f"{skill_field}__{FIELDS['skill_name']}", 10, total)
    for key, out, limit in (
        ("company", "companies", 8), ("location", "locations", 8),
        ("job_type", "job_types", 8), ("experience", "levels", 8),
    ):
        field = _f(key)
        if field:
            result[out] = _top(qs, field, limit, total)

    posted = _f("posted")
    if posted:
        since = timezone.now() - timedelta(days=365)
        rows = (
            qs.filter(**{f"{posted}__gte": since})
            .annotate(month=TruncMonth(posted))
            .values("month")
            .annotate(n=Count("id", distinct=True))
            .order_by("month")
        )
        result["trend"] = [
            {"label": r["month"].strftime("%b %Y"), "count": r["n"]} for r in rows if r["month"]
        ]

    # Plain-language insights
    if result["skills"]:
        top = result["skills"][0]
        result["insights"].append(f"{top['label']} is asked for in {top['percent']}% of these jobs.")
    if result["locations"]:
        top = result["locations"][0]
        result["insights"].append(f"Most of these jobs are in {top['label']} ({top['count']} of {total}).")
    if result["companies"]:
        top = result["companies"][0]
        result["insights"].append(f"{top['label']} is hiring the most here ({top['count']} jobs).")
    if len(result["trend"]) >= 2:
        first, last = result["trend"][0]["count"], result["trend"][-1]["count"]
        if last > first:
            result["insights"].append("Postings are going up compared with the start of the year.")
        elif last < first:
            result["insights"].append("Postings are going down compared with the start of the year.")
    return result


def order_recent(qs):
    posted = _f("posted")
    return qs.order_by(f"-{posted}" if posted else "-pk")


def clean_query_string(raw):
    """Keep only the filter keys we know, so a saved filter can't carry junk."""
    parsed = QueryDict(raw or "")
    kept = QueryDict(mutable=True)
    for key in ALLOWED_KEYS:
        for value in parsed.getlist(key):
            if value:
                kept.appendlist(key, value[:100])
    return kept.urlencode()