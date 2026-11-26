from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import UserRole
from .forms import CohortForm, JoinCohortForm
from .models import Cohort, CohortMembership
from .services.analytics import build_cohort_dashboard


def _is_professor(user) -> bool:
    if not user.is_authenticated:
        return False
    role_profile = getattr(user, 'role_profile', None)
    return bool(role_profile and role_profile.role == UserRole.PROFESSOR)


@login_required
def student_cohorts_view(request):
    """List the student's joined cohorts and allow joining by code."""
    memberships = (
        CohortMembership.objects
        .filter(student=request.user)
        .select_related('cohort', 'cohort__professor', 'cohort__professor__role_profile')
        .order_by('-joined_at')
    )
    return render(request, 'cohorts/student_cohorts.html', {
        'memberships': memberships,
        'join_form': JoinCohortForm(),
    })


@login_required
@require_POST
def join_cohort_view(request):
    """Join a cohort using a professor-provided join code (private by default)."""
    form = JoinCohortForm(request.POST)
    if form.is_valid():
        code = form.cleaned_data['join_code'].strip().upper()
        cohort = Cohort.objects.filter(join_code__iexact=code).first()
        if not cohort:
            messages.error(request, "No cohort found with that join code.")
        else:
            _, created = CohortMembership.objects.get_or_create(
                cohort=cohort,
                student=request.user,
            )
            if created:
                messages.success(
                    request,
                    f"Joined cohort '{cohort.name}'. Your details are private by default.",
                )
            else:
                messages.info(request, f"You are already a member of '{cohort.name}'.")
    else:
        messages.error(request, "Please enter a valid cohort join code.")
    return redirect('cohorts:student_cohorts')


@login_required
@require_POST
def leave_cohort_view(request, pk):
    """Remove the logged-in student's membership from a cohort."""
    membership = get_object_or_404(CohortMembership, pk=pk, student=request.user)
    cohort_name = membership.cohort.name
    membership.delete()
    messages.success(request, f"You have left '{cohort_name}'.")
    return redirect('cohorts:student_cohorts')


@login_required
@require_POST
def toggle_share_details_view(request, pk):
    """Toggle whether the student shares summary details (name, role, score) with the professor."""
    membership = get_object_or_404(CohortMembership, pk=pk, student=request.user)
    membership.share_details = not membership.share_details
    membership.save(update_fields=['share_details'])
    if membership.share_details:
        messages.success(
            request,
            f"You are now sharing your name, target role, and score with '{membership.cohort.name}'.",
        )
    else:
        messages.info(
            request,
            f"Your details in '{membership.cohort.name}' are now private.",
        )
    return redirect('cohorts:student_cohorts')


@login_required
def professor_cohorts_view(request):
    """Professor-only page listing their own cohorts and creation form."""
    if not _is_professor(request.user):
        raise PermissionDenied("Only professors can access cohorts.")

    cohorts = (
        Cohort.objects
        .filter(professor=request.user)
        .annotate(member_count=Count('memberships'))
        .order_by('-created_at')
    )
    return render(request, 'cohorts/professor_cohorts.html', {
        'cohorts': cohorts,
        'form': CohortForm(),
    })


@login_required
@require_POST
def create_cohort_view(request):
    """Professor-only POST endpoint to create a new cohort with a random join code."""
    if not _is_professor(request.user):
        raise PermissionDenied("Only professors can create cohorts.")

    form = CohortForm(request.POST)
    if form.is_valid():
        cohort = form.save(commit=False)
        cohort.professor = request.user
        cohort.save()
        messages.success(
            request,
            f"Cohort '{cohort.name}' created. Share join code {cohort.join_code} with your students.",
        )
        return redirect('cohorts:professor_dashboard', pk=cohort.pk)

    messages.error(request, "Please enter a valid cohort name.")
    return redirect('cohorts:professor_cohorts')


@login_required
def professor_cohort_dashboard_view(request, pk):
    """Professor-only dashboard for a single owned cohort (404 for other professors)."""
    if not _is_professor(request.user):
        raise PermissionDenied("Only professors can access cohort dashboards.")

    cohort = get_object_or_404(Cohort, pk=pk, professor=request.user)
    context = build_cohort_dashboard(cohort)
    return render(request, 'cohorts/professor_dashboard.html', context)
