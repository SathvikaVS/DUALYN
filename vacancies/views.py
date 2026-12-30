from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import UserRole
from analysis.models import SkillAnalysis
from analysis.services.gap_engine import run_analysis
from collaborators.models import CollaboratorProfile
from jobs.models import JobRole, JobSkill
from recommendations.services.recommendation_engine import generate_recommendations
from .forms import MAX_OPEN_VACANCIES, VacancyForm
from .models import Vacancy

VALID_EMPLOYMENT_TYPES = {choice[0] for choice in Vacancy.EMPLOYMENT_CHOICES}
VALID_WORK_MODES = {choice[0] for choice in Vacancy.WORK_MODE_CHOICES}
VALID_EXPERIENCE_LEVELS = {choice[0] for choice in Vacancy.EXPERIENCE_CHOICES}
ALLOWED_STATUS_VALUES = {
    Vacancy.STATUS_DRAFT,
    Vacancy.STATUS_OPEN,
    Vacancy.STATUS_CLOSED,
}


def approved_collaborator_required(view_func):
    """Require login and an approved CollaboratorProfile, attaching it as request.collaborator_profile."""
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        profile = CollaboratorProfile.objects.filter(user=request.user).first()
        if not profile:
            return redirect('collaborators:apply')
        if profile.status != CollaboratorProfile.STATUS_APPROVED:
            return redirect('collaborators:workspace')
        request.collaborator_profile = profile
        return view_func(request, *args, **kwargs)
    return _wrapped


def directory_view(request):
    """Public directory of open, approved, non-hidden, non-expired vacancies."""
    qs = Vacancy.objects.public().select_related('collaborator', 'job_role')

    roles = list(JobRole.objects.order_by('title'))
    valid_role_ids = {r.pk for r in roles}

    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(collaborator__organization__icontains=q)
            | Q(location__icontains=q)
            | Q(job_role__title__icontains=q)
            | Q(description__icontains=q)
        )

    selected_type = (request.GET.get('type') or '').strip().lower()
    if selected_type in VALID_EMPLOYMENT_TYPES:
        qs = qs.filter(employment_type=selected_type)
    else:
        selected_type = ''

    selected_mode = (request.GET.get('mode') or '').strip().lower()
    if selected_mode in VALID_WORK_MODES:
        qs = qs.filter(work_mode=selected_mode)
    else:
        selected_mode = ''

    selected_level = (request.GET.get('level') or '').strip().lower()
    if selected_level in VALID_EXPERIENCE_LEVELS:
        qs = qs.filter(experience_level=selected_level)
    else:
        selected_level = ''

    selected_role = ''
    role_raw = (request.GET.get('role') or '').strip()
    if role_raw:
        try:
            role_id = int(role_raw)
            if role_id in valid_role_ids:
                selected_role = role_id
                qs = qs.filter(job_role_id=role_id)
        except (TypeError, ValueError):
            pass

    paginator = Paginator(qs, 12)
    page_obj = paginator.get_page(request.GET.get('page'))
    vacancies = list(page_obj.object_list)

    is_student = False
    if request.user.is_authenticated:
        role_profile = getattr(request.user, 'role_profile', None)
        is_student = role_profile is None or role_profile.role == UserRole.STUDENT

    match_by_role = {}
    if is_student and vacancies:
        role_ids = {v.job_role_id for v in vacancies if v.job_role_id}
        if role_ids:
            analyses = (
                SkillAnalysis.objects
                .filter(student=request.user, job_role_id__in=role_ids)
                .order_by('job_role_id', '-created_at', '-pk')
                .values_list('job_role_id', 'readiness_score')
            )
            for job_role_id, score in analyses:
                if job_role_id not in match_by_role:
                    match_by_role[job_role_id] = round(float(score))

    for vacancy in vacancies:
        vacancy.student_match = match_by_role.get(vacancy.job_role_id) if is_student else None

    return render(request, 'vacancies/directory.html', {
        'page_obj': page_obj,
        'vacancies': vacancies,
        'q': q,
        'selected_type': selected_type,
        'selected_mode': selected_mode,
        'selected_level': selected_level,
        'selected_role': selected_role,
        'roles': roles,
        'employment_choices': Vacancy.EMPLOYMENT_CHOICES,
        'work_mode_choices': Vacancy.WORK_MODE_CHOICES,
        'experience_choices': Vacancy.EXPERIENCE_CHOICES,
    })


def detail_view(request, slug):
    """Public vacancy detail page; owners can preview non-public vacancies."""
    vacancy = get_object_or_404(
        Vacancy.objects.select_related('collaborator', 'job_role'),
        slug=slug,
    )
    is_owner = request.user.is_authenticated and vacancy.collaborator.user_id == request.user.pk
    if not vacancy.is_public and not is_owner:
        raise Http404('Vacancy not found.')

    is_preview = is_owner and not vacancy.is_public
    collaborator_is_public = (
        vacancy.collaborator.status == CollaboratorProfile.STATUS_APPROVED
        and vacancy.collaborator.is_public
    )

    skill_rows = []
    latest_analysis = None
    existing_application = None
    if request.user.is_authenticated and not is_owner:
        from applications.models import Application
        existing_application = (
            Application.objects
            .filter(vacancy=vacancy, student=request.user)
            .exclude(status=Application.STATUS_WITHDRAWN)
            .first()
        )
    if vacancy.job_role_id:
        top_job_skills = list(
            JobSkill.objects
            .filter(job_role_id=vacancy.job_role_id)
            .select_related('skill')
            .order_by('-importance_weight', 'skill__name')[:10]
        )
        if request.user.is_authenticated:
            latest_analysis = (
                SkillAnalysis.objects
                .filter(student=request.user, job_role_id=vacancy.job_role_id)
                .prefetch_related('gaps')
                .order_by('-created_at', '-pk')
                .first()
            )
        gap_by_skill = (
            {gap.skill_id: gap for gap in latest_analysis.gaps.all()}
            if latest_analysis else {}
        )
        for js in top_job_skills:
            gap = gap_by_skill.get(js.skill_id)
            skill_rows.append({
                'job_skill': js,
                'gap_status': gap.status if gap else None,
                'gap_status_label': gap.get_status_display() if gap else None,
            })

    return render(request, 'vacancies/detail.html', {
        'vacancy': vacancy,
        'is_owner': is_owner,
        'is_preview': is_preview,
        'collaborator_is_public': collaborator_is_public,
        'existing_application': existing_application,
        'skill_rows': skill_rows,
        'latest_analysis': latest_analysis,
    })


@login_required
@require_POST
def check_match_view(request, slug):
    """Run a new immutable SkillAnalysis snapshot for a public vacancy's role."""
    vacancy = get_object_or_404(
        Vacancy.objects.public().select_related('job_role'),
        slug=slug,
    )
    if not vacancy.job_role:
        messages.warning(request, 'This vacancy does not have a target role linked for matching.')
        return redirect('vacancies:detail', slug=vacancy.slug)

    analysis = run_analysis(request.user, vacancy.job_role)
    generate_recommendations(analysis)
    return redirect('analysis:report', pk=analysis.pk)


@approved_collaborator_required
def manage_view(request):
    """Collaborator workspace to manage own vacancies."""
    profile = request.collaborator_profile

    vacancies = list(
        Vacancy.objects
        .filter(collaborator=profile)
        .select_related('job_role')
        .annotate(
            active_applications_count=Count(
                'applications',
                filter=~Q(applications__status='withdrawn'),
            ),
            new_applications_count=Count(
                'applications',
                filter=Q(applications__status='submitted'),
            ),
        )
        .order_by('-updated_at', '-created_at', '-pk')
    )
    open_count = sum(1 for v in vacancies if v.status == Vacancy.STATUS_OPEN)

    return render(request, 'vacancies/manage.html', {
        'profile': profile,
        'vacancies': vacancies,
        'open_count': open_count,
        'max_open': MAX_OPEN_VACANCIES,
    })


@approved_collaborator_required
def create_view(request):
    """Create a new vacancy owned by the logged-in approved collaborator."""
    profile = request.collaborator_profile

    if request.method == 'POST':
        form = VacancyForm(request.POST, collaborator=profile)
        if form.is_valid():
            vacancy = form.save(commit=False)
            vacancy.collaborator = profile
            vacancy.save()
            messages.success(request, f"Vacancy '{vacancy.title}' created.")
            return redirect('vacancies:manage')
    else:
        form = VacancyForm(collaborator=profile)

    return render(request, 'vacancies/form.html', {
        'form': form,
        'profile': profile,
        'is_edit': False,
    })


@approved_collaborator_required
def edit_view(request, slug):
    """Edit an existing vacancy owned by the logged-in approved collaborator."""
    profile = request.collaborator_profile

    vacancy = get_object_or_404(Vacancy, slug=slug, collaborator=profile)

    if request.method == 'POST':
        form = VacancyForm(request.POST, instance=vacancy, collaborator=profile)
        if form.is_valid():
            form.save()
            messages.success(request, f"Vacancy '{vacancy.title}' updated.")
            return redirect('vacancies:manage')
    else:
        form = VacancyForm(instance=vacancy, collaborator=profile)

    return render(request, 'vacancies/form.html', {
        'form': form,
        'profile': profile,
        'vacancy': vacancy,
        'is_edit': True,
    })


@approved_collaborator_required
@require_POST
def status_view(request, slug):
    """POST-only status transition for an owned vacancy."""
    profile = request.collaborator_profile

    vacancy = get_object_or_404(Vacancy, slug=slug, collaborator=profile)
    new_status = (request.POST.get('status') or '').strip().lower()
    if new_status not in ALLOWED_STATUS_VALUES:
        messages.error(request, 'Invalid vacancy status.')
        return redirect('vacancies:manage')

    if new_status == Vacancy.STATUS_OPEN:
        if vacancy.deadline and vacancy.deadline < timezone.localdate():
            messages.error(request, 'Cannot reopen an expired vacancy. Update the deadline first.')
            return redirect('vacancies:manage')
        if vacancy.status != Vacancy.STATUS_OPEN:
            open_count = (
                Vacancy.objects
                .filter(collaborator=profile, status=Vacancy.STATUS_OPEN)
                .exclude(pk=vacancy.pk)
                .count()
            )
            if open_count >= MAX_OPEN_VACANCIES:
                messages.error(
                    request,
                    f'You can have at most {MAX_OPEN_VACANCIES} open vacancies at a time.',
                )
                return redirect('vacancies:manage')

    vacancy.status = new_status
    vacancy.save()
    messages.success(
        request,
        f"Vacancy '{vacancy.title}' is now {vacancy.get_status_display().lower()}.",
    )
    return redirect('vacancies:manage')


@approved_collaborator_required
@require_POST
def delete_view(request, slug):
    """POST-only deletion of an owned vacancy."""
    profile = request.collaborator_profile

    vacancy = get_object_or_404(Vacancy, slug=slug, collaborator=profile)
    title = vacancy.title
    vacancy.delete()
    messages.info(request, f"Vacancy '{title}' deleted.")
    return redirect('vacancies:manage')
