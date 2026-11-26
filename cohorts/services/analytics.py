"""Deterministic cohort aggregation service preserving student privacy."""
from collections import defaultdict
from typing import Any, Dict, List

from analysis.models import SkillAnalysis

MIN_MEMBERS_FOR_AGGREGATES = 5
MISSING_STATUSES = ('missing', 'not_assessed')


def _student_display_name(user) -> str:
    profile = getattr(user, 'student_profile', None)
    if profile and profile.Full_name:
        return profile.Full_name
    full_name = user.get_full_name()
    if full_name:
        return full_name
    return user.username


def build_cohort_dashboard(cohort) -> Dict[str, Any]:
    """Compute cohort dashboard data from each member's latest SkillAnalysis.

    Aggregates (most common missing skills and average readiness per target role)
    are withheld whenever fewer than 5 members have at least one analysis.
    Individual rows contain only (name, target role, score) and only for
    members who opted in via share_details=True.
    """
    memberships = list(
        cohort.memberships
        .select_related('student', 'student__student_profile')
        .order_by('-joined_at')
    )
    total_members = len(memberships)

    student_ids = [m.student_id for m in memberships]
    latest_by_student: Dict[int, SkillAnalysis] = {}
    if student_ids:
        analyses = (
            SkillAnalysis.objects
            .filter(student_id__in=student_ids)
            .select_related('job_role')
            .prefetch_related('gaps__skill')
            .order_by('student_id', '-created_at', '-pk')
        )
        for analysis in analyses:
            if analysis.student_id not in latest_by_student:
                latest_by_student[analysis.student_id] = analysis

    members_with_analysis = len(latest_by_student)
    has_enough_for_aggregates = members_with_analysis >= MIN_MEMBERS_FOR_AGGREGATES

    missing_skills: List[Dict[str, Any]] = []
    role_readiness: List[Dict[str, Any]] = []

    if has_enough_for_aggregates:
        skill_counts: Dict[str, int] = defaultdict(int)
        role_scores: Dict[str, List[float]] = defaultdict(list)

        for analysis in latest_by_student.values():
            role_scores[analysis.job_role.title].append(float(analysis.readiness_score))
            seen_skills = set()
            for gap in analysis.gaps.all():
                if gap.status in MISSING_STATUSES and gap.skill_id not in seen_skills:
                    seen_skills.add(gap.skill_id)
                    skill_counts[gap.skill.name] += 1

        missing_skills = [
            {
                'skill_name': name,
                'missing_count': count,
                'percentage': round((count / members_with_analysis) * 100, 1),
            }
            for name, count in sorted(skill_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        ]

        role_readiness = [
            {
                'role_title': role_title,
                'student_count': len(scores),
                'avg_readiness': round(sum(scores) / len(scores), 1),
            }
            for role_title, scores in sorted(
                role_scores.items(),
                key=lambda kv: (-len(kv[1]), -(sum(kv[1]) / len(kv[1])), kv[0]),
            )
        ]

    shared_members = []
    for membership in memberships:
        if not membership.share_details:
            continue
        latest = latest_by_student.get(membership.student_id)
        shared_members.append({
            'display_name': _student_display_name(membership.student),
            'target_role': latest.job_role.title if latest else None,
            'readiness_score': round(float(latest.readiness_score), 1) if latest else None,
        })

    return {
        'cohort': cohort,
        'total_members': total_members,
        'members_with_analysis': members_with_analysis,
        'min_students': MIN_MEMBERS_FOR_AGGREGATES,
        'has_enough_for_aggregates': has_enough_for_aggregates,
        'missing_skills': missing_skills,
        'role_readiness': role_readiness,
        'shared_members': shared_members,
        'shared_count': len(shared_members),
    }
