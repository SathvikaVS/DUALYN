import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from vacancies.models import Vacancy
from vacancies.views import approved_collaborator_required
from .forms import ApplicationForm
from .models import Application
from .services import eligibility_problem


@login_required
def apply_view(request, slug):
    """Submit or reopen an internship/job application on a public DUALYN vacancy."""
    vacancy = get_object_or_404(
        Vacancy.objects.public().select_related('collaborator', 'job_role'),
        slug=slug,
    )

    problem = eligibility_problem(request.user, vacancy)
    if problem:
        messages.warning(request, problem)
        return redirect('vacancies:detail', slug=vacancy.slug)

    if request.method == 'POST':
        form = ApplicationForm(request.POST, student=request.user, vacancy=vacancy)
        if form.is_valid():
            now = timezone.now()
            share_match = bool(form.cleaned_data.get('share_match'))
            match_score = None
            match_checked_at = None
            if share_match and form.latest_analysis is not None:
                match_score = float(form.latest_analysis.readiness_score)
                match_checked_at = form.latest_analysis.created_at

            try:
                with transaction.atomic():
                    existing = (
                        Application.objects
                        .select_for_update()
                        .filter(vacancy=vacancy, student=request.user)
                        .first()
                    )
                    if existing and existing.status == Application.STATUS_WITHDRAWN:
                        app = existing
                        app.applicant_name = form.cleaned_data['applicant_name']
                        app.contact_email = form.cleaned_data['contact_email']
                        app.cover_note = form.cleaned_data['cover_note']
                        app.resume = form.cleaned_data.get('resume')
                        app.vacancy_title = vacancy.title
                        app.organization = vacancy.collaborator.organization
                        app.share_match = share_match
                        app.match_score = match_score
                        app.match_checked_at = match_checked_at
                        app.status = Application.STATUS_SUBMITTED
                        app.applied_at = now
                        app.status_changed_at = now
                        app.save()
                    elif existing:
                        messages.info(request, 'You have already applied to this vacancy.')
                        return redirect('vacancies:detail', slug=vacancy.slug)
                    else:
                        app = form.save(commit=False)
                        app.vacancy = vacancy
                        app.student = request.user
                        app.vacancy_title = vacancy.title
                        app.organization = vacancy.collaborator.organization
                        app.share_match = share_match
                        app.match_score = match_score
                        app.match_checked_at = match_checked_at
                        app.status = Application.STATUS_SUBMITTED
                        app.status_changed_at = now
                        app.save()
            except IntegrityError:
                messages.info(request, 'You have already applied to this vacancy.')
                return redirect('applications:mine')

            messages.success(
                request,
                f"Application submitted to {vacancy.collaborator.organization} for '{vacancy.title}'.",
            )
            return redirect('applications:mine')
    else:
        form = ApplicationForm(student=request.user, vacancy=vacancy)

    return render(request, 'applications/apply.html', {
        'vacancy': vacancy,
        'form': form,
        'latest_analysis': form.latest_analysis,
    })


@login_required
def mine_view(request):
    """List the logged-in student's own applications with no per-row queries."""
    applications = list(
        Application.objects
        .filter(student=request.user)
        .select_related('vacancy', 'vacancy__collaborator', 'resume')
        .order_by('-applied_at', '-pk')
    )
    rows = []
    for app in applications:
        resume_name = os.path.basename(app.resume.file.name) if app.resume and app.resume.file else None
        rows.append({
            'app': app,
            'resume_name': resume_name,
            'is_removed': app.vacancy is None,
            'is_closed': bool(app.vacancy is not None and not app.vacancy.is_public),
        })

    return render(request, 'applications/mine.html', {'rows': rows})


@login_required
@require_POST
def withdraw_view(request, reference):
    """POST-only withdrawal of the logged-in student's own application."""
    app = get_object_or_404(Application, reference=reference, student=request.user)
    if app.can_withdraw:
        app.status = Application.STATUS_WITHDRAWN
        app.status_changed_at = timezone.now()
        app.save(update_fields=['status', 'status_changed_at', 'updated_at'])
        messages.info(request, f"Your application for '{app.vacancy_title}' has been withdrawn.")
    else:
        messages.info(request, 'This application has already been withdrawn.')
    return redirect('applications:mine')


@approved_collaborator_required
def employer_inbox_view(request, slug):
    """Employer inbox for an owned vacancy; hides all personal details for withdrawn applications."""
    profile = request.collaborator_profile
    vacancy = get_object_or_404(Vacancy, slug=slug, collaborator=profile)

    applications = list(
        Application.objects
        .filter(vacancy=vacancy)
        .select_related('resume')
        .order_by('-applied_at', '-pk')
    )

    inbox_rows = []
    active_count = 0
    for app in applications:
        if app.status == Application.STATUS_WITHDRAWN:
            inbox_rows.append({
                'reference': app.reference,
                'status': app.status,
                'status_display': app.get_status_display(),
                'applied_at': app.applied_at,
                'is_withdrawn': True,
            })
        else:
            active_count += 1
            resume_name = os.path.basename(app.resume.file.name) if app.resume and app.resume.file else None
            inbox_rows.append({
                'app': app,
                'reference': app.reference,
                'status': app.status,
                'status_display': app.get_status_display(),
                'applied_at': app.applied_at,
                'is_withdrawn': False,
                'resume_name': resume_name,
            })

    return render(request, 'applications/inbox.html', {
        'profile': profile,
        'vacancy': vacancy,
        'inbox_rows': inbox_rows,
        'active_count': active_count,
        'employer_status_choices': Application.EMPLOYER_STATUS_CHOICES,
    })


@approved_collaborator_required
@require_POST
def employer_status_view(request, reference):
    """POST-only status update by the vacancy owner; never modifies withdrawn applications."""
    profile = request.collaborator_profile
    app = get_object_or_404(
        Application.objects.select_related('vacancy'),
        reference=reference,
        vacancy__collaborator=profile,
    )

    if app.status == Application.STATUS_WITHDRAWN:
        messages.warning(request, 'Withdrawn applications cannot be modified.')
        return redirect('applications:manage', slug=app.vacancy.slug)

    new_status = (request.POST.get('status') or '').strip().lower()
    if new_status not in Application.EMPLOYER_STATUSES:
        messages.error(request, 'Invalid application status.')
        return redirect('applications:manage', slug=app.vacancy.slug)

    app.status = new_status
    app.status_changed_at = timezone.now()
    app.save(update_fields=['status', 'status_changed_at', 'updated_at'])
    messages.success(request, f"Updated application status to {app.get_status_display()}.")
    return redirect('applications:manage', slug=app.vacancy.slug)


@approved_collaborator_required
def resume_download_view(request, reference):
    """Serve attached resume as an attachment strictly to the vacancy owner when not withdrawn."""
    profile = request.collaborator_profile
    app = get_object_or_404(
        Application.objects.select_related('resume', 'vacancy'),
        reference=reference,
        vacancy__collaborator=profile,
    )

    if app.status == Application.STATUS_WITHDRAWN or not app.resume or not app.resume.file:
        raise Http404('Resume not available.')

    try:
        file_handle = app.resume.file.open('rb')
    except (FileNotFoundError, OSError, ValueError):
        raise Http404('Resume file is missing.')

    filename = os.path.basename(app.resume.file.name) or 'resume.pdf'
    return FileResponse(file_handle, as_attachment=True, filename=filename)
