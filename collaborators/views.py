from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import ApplicationForm, ProfileForm
from .models import CollaboratorProfile
from .services import reject_profile, reopen_rejected_profile

ALLOWED_TYPES = {
    CollaboratorProfile.TYPE_COMPANY,
    CollaboratorProfile.TYPE_PROFESSOR,
}


def directory_view(request):
    """Public directory of approved, visible company and professor collaborators."""
    public_qs = CollaboratorProfile.objects.public().prefetch_related('focus_skills')

    type_rows = public_qs.values('collaborator_type').annotate(total=Count('id'))
    counts_by_type = {row['collaborator_type']: row['total'] for row in type_rows}
    company_count = counts_by_type.get(CollaboratorProfile.TYPE_COMPANY, 0)
    professor_count = counts_by_type.get(CollaboratorProfile.TYPE_PROFESSOR, 0)
    total_count = company_count + professor_count

    selected_type = (request.GET.get('type') or '').strip().lower()
    if selected_type not in ALLOWED_TYPES:
        selected_type = ''

    filtered_qs = public_qs
    if selected_type:
        filtered_qs = filtered_qs.filter(collaborator_type=selected_type)

    query = (request.GET.get('q') or '').strip()
    if query:
        filtered_qs = filtered_qs.filter(
            Q(organization__icontains=query)
            | Q(display_name__icontains=query)
            | Q(headline__icontains=query)
            | Q(focus_skills__name__icontains=query)
        ).distinct()

    paginator = Paginator(filtered_qs, 12)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'collaborators/directory.html', {
        'page_obj': page_obj,
        'profiles': page_obj.object_list,
        'selected_type': selected_type,
        'query': query,
        'total_count': total_count,
        'company_count': company_count,
        'professor_count': professor_count,
    })


def detail_view(request, slug):
    """Public detail page for an approved and public collaborator profile."""
    profile = get_object_or_404(
        CollaboratorProfile.objects.public().prefetch_related('focus_skills'),
        slug=slug,
    )
    return render(request, 'collaborators/detail.html', {'profile': profile})


@login_required
def apply_view(request):
    """Apply to join the collaborator network; creates a PENDING profile once per user."""
    if CollaboratorProfile.objects.filter(user=request.user).exists():
        return redirect('collaborators:workspace')

    if request.method == 'POST':
        form = ApplicationForm(request.POST)
        if form.is_valid():
            profile = form.save(commit=False)
            profile.user = request.user
            profile.status = CollaboratorProfile.STATUS_PENDING
            try:
                with transaction.atomic():
                    profile.save()
                    form.save_m2m()
            except IntegrityError:
                messages.info(request, 'You already have a collaborator profile.')
                return redirect('collaborators:workspace')
            messages.success(request, 'Application received! Your collaborator profile is pending review.')
            return redirect('collaborators:workspace')
    else:
        form = ApplicationForm()

    return render(request, 'collaborators/apply.html', {'form': form})


@login_required
def workspace_view(request):
    """Private owner workspace showing profile status and quick actions."""
    profile = (
        CollaboratorProfile.objects
        .filter(user=request.user)
        .prefetch_related('focus_skills')
        .first()
    )
    if not profile:
        return redirect('collaborators:apply')

    return render(request, 'collaborators/workspace.html', {'profile': profile})


@login_required
def edit_view(request):
    """Owner-only edit page; saving a rejected profile moves it back to pending review."""
    profile = CollaboratorProfile.objects.filter(user=request.user).first()
    if not profile:
        return redirect('collaborators:apply')

    if request.method == 'POST':
        was_rejected = profile.status == CollaboratorProfile.STATUS_REJECTED
        form = ProfileForm(request.POST, instance=profile)
        if form.is_valid():
            updated = form.save()
            if was_rejected:
                reopen_rejected_profile(updated)
                messages.info(request, 'Profile updated and resubmitted for review.')
            else:
                messages.success(request, 'Your collaborator profile has been updated.')
            return redirect('collaborators:workspace')
    else:
        form = ProfileForm(instance=profile)

    return render(request, 'collaborators/edit.html', {
        'form': form,
        'profile': profile,
    })


@login_required
@require_POST
def withdraw_view(request):
    """POST-only withdrawal: reverts verified collaborator role and deletes the profile."""
    profile = get_object_or_404(CollaboratorProfile, user=request.user)
    with transaction.atomic():
        reject_profile(profile)
        profile.delete()
    messages.info(request, 'Your collaborator profile has been withdrawn.')
    return redirect('collaborators:directory')
