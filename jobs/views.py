from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseForbidden, Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST

from accounts.models import UserRole
from analysis.services.best_fit import rank_company_roles_for
from skills.models import Skill
from .forms import JobRoleForm, JobSkillForm
from .models import JobRole, JobSkill


def is_company_user(user) -> bool:
    if not user.is_authenticated:
        return False
    role_profile = getattr(user, 'role_profile', None)
    return bool(role_profile and role_profile.role == UserRole.COMPANY)


def is_verified_company(user) -> bool:
    if not user.is_authenticated:
        return False
    role_profile = getattr(user, 'role_profile', None)
    return bool(
        role_profile
        and role_profile.role == UserRole.COMPANY
        and role_profile.is_verified
    )


def is_admin_user(user) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    role_profile = getattr(user, 'role_profile', None)
    return bool(role_profile and role_profile.role == UserRole.ADMIN)


@login_required
def student_company_roles_view(request):
    """
    Lists published, company-owned job roles for the logged-in student,
    with their own match percentage computed per request and not saved.
    Companies never see student data through this or any company view.
    """
    ranked_roles = rank_company_roles_for(request.user)
    return render(request, 'jobs/company_roles.html', {
        'ranked_roles': ranked_roles,
    })


@login_required
def manage_roles_view(request):
    """
    Company workspace to view and manage published/unpublished roles.
    Unverified companies see a 'pending verification' notice and cannot publish.
    Students and professors cannot access this view (403).
    """
    if not (is_company_user(request.user) or is_admin_user(request.user)):
        raise PermissionDenied("Only company representatives and administrators can manage roles.")

    if is_admin_user(request.user):
        roles = (
            JobRole.objects.filter(owner__isnull=False)
            .select_related('owner', 'owner__role_profile')
            .prefetch_related('job_skills__skill')
            .order_by('-created_at')
        )
        return render(request, 'jobs/manage_roles.html', {
            'roles': roles,
            'is_verified': True,
            'is_admin': True,
        })

    is_verified = request.user.role_profile.is_verified
    roles = (
        request.user.job_roles
        .prefetch_related('job_skills__skill')
        .order_by('-created_at')
    )
    return render(request, 'jobs/manage_roles.html', {
        'roles': roles,
        'is_verified': is_verified,
        'is_admin': False,
    })


@login_required
def create_role_view(request):
    """
    Creates a new company job role with required skills.
    Unverified companies cannot publish roles (blocked with pending verification notice).
    Students and professors cannot create roles (403).
    """
    if not (is_company_user(request.user) or is_admin_user(request.user)):
        raise PermissionDenied("Only verified companies and administrators can create job roles.")

    if is_company_user(request.user) and not request.user.role_profile.is_verified:
        if request.method == 'POST':
            messages.error(request, "Your company account is pending verification and cannot publish roles.")
            return HttpResponseForbidden("Your company account is pending verification.")
        messages.warning(request, "Your company account is pending verification and cannot publish roles.")
        return render(request, 'jobs/create_role.html', {
            'is_verified': False,
            'form': JobRoleForm(),
            'skill_form': JobSkillForm(),
        })

    if request.method == 'POST':
        form = JobRoleForm(request.POST)
        if form.is_valid():
            role = form.save(commit=False)
            role.owner = request.user

            if 'is_published' in request.POST:
                raw_pub = request.POST.get('is_published')
                role.is_published = raw_pub in ('on', 'true', 'True', '1', True)
            else:
                role.is_published = True

            role.save()

            # Handle optional initial skill attached during creation
            skill_id = request.POST.get('skill')
            if skill_id:
                try:
                    skill = Skill.objects.get(pk=skill_id)
                    weight = int(request.POST.get('importance_weight', 3))
                    level = request.POST.get('required_level', 'Intermediate')
                    JobSkill.objects.create(
                        job_role=role,
                        skill=skill,
                        importance_weight=weight,
                        required_level=level
                    )
                except Exception:
                    pass

            messages.success(request, f"Job role '{role.title}' created successfully.")
            return redirect('jobs:edit_role', pk=role.pk)
        else:
            skill_form = JobSkillForm()
    else:
        form = JobRoleForm(initial={'is_published': True})
        skill_form = JobSkillForm()

    return render(request, 'jobs/create_role.html', {
        'form': form,
        'skill_form': skill_form,
        'is_verified': True,
    })


@login_required
def edit_role_view(request, pk):
    """
    Edits a company job role and its required skills.
    A company can ONLY edit its own roles (404 for other companies' roles).
    Admin can edit any role.
    """
    if not (is_company_user(request.user) or is_admin_user(request.user)):
        raise PermissionDenied("Only companies and administrators can edit job roles.")

    if is_admin_user(request.user):
        role = get_object_or_404(JobRole, pk=pk)
    else:
        if not request.user.role_profile.is_verified:
            raise PermissionDenied("Your company account is pending verification.")
        role = get_object_or_404(JobRole, pk=pk, owner=request.user)

    action = request.POST.get('action')
    if request.method == 'POST':
        if action == 'add_skill' or ('skill' in request.POST and action != 'update_role'):
            skill_form = JobSkillForm(request.POST)
            if skill_form.is_valid():
                skill = skill_form.cleaned_data['skill']
                weight = skill_form.cleaned_data['importance_weight']
                level = skill_form.cleaned_data['required_level']
                JobSkill.objects.update_or_create(
                    job_role=role,
                    skill=skill,
                    defaults={
                        'importance_weight': weight,
                        'required_level': level,
                    }
                )
                messages.success(request, f"Required skill '{skill.name}' updated for '{role.title}'.")
                return redirect('jobs:edit_role', pk=role.pk)
            role_form = JobRoleForm(instance=role)
        else:
            role_form = JobRoleForm(request.POST, instance=role)
            if role_form.is_valid():
                saved_role = role_form.save(commit=False)
                if 'is_published' in request.POST:
                    saved_role.is_published = request.POST.get('is_published') in ('on', 'true', 'True', '1', True)
                saved_role.save()
                messages.success(request, f"Role '{saved_role.title}' updated successfully.")
                return redirect('jobs:edit_role', pk=role.pk)
            skill_form = JobSkillForm()
    else:
        role_form = JobRoleForm(instance=role)
        skill_form = JobSkillForm()

    job_skills = role.job_skills.select_related('skill').all()
    return render(request, 'jobs/edit_role.html', {
        'role': role,
        'job_skills': job_skills,
        'role_form': role_form,
        'skill_form': skill_form,
    })


@login_required
@require_POST
def unpublish_role_view(request, pk):
    """
    Unpublishes a company role so students cannot see or match against it.
    A company can ONLY unpublish its own roles (404 for other companies' roles).
    """
    if not (is_company_user(request.user) or is_admin_user(request.user)):
        raise PermissionDenied("Only companies and administrators can unpublish roles.")

    if is_admin_user(request.user):
        role = get_object_or_404(JobRole, pk=pk)
    else:
        role = get_object_or_404(JobRole, pk=pk, owner=request.user)

    role.is_published = False
    role.save()
    messages.success(request, f"Role '{role.title}' has been unpublished.")
    next_url = request.POST.get('next')
    return redirect(next_url or 'jobs:manage_roles')


@login_required
@require_POST
def publish_role_view(request, pk):
    """
    Publishes a company role so students can match against it.
    Unverified companies cannot publish roles.
    """
    if not (is_company_user(request.user) or is_admin_user(request.user)):
        raise PermissionDenied("Only companies and administrators can publish roles.")

    if is_company_user(request.user) and not request.user.role_profile.is_verified:
        return HttpResponseForbidden("Your company account is pending verification and cannot publish roles.")

    if is_admin_user(request.user):
        role = get_object_or_404(JobRole, pk=pk)
    else:
        role = get_object_or_404(JobRole, pk=pk, owner=request.user)

    role.is_published = True
    role.save()
    messages.success(request, f"Role '{role.title}' has been published.")
    next_url = request.POST.get('next')
    return redirect(next_url or 'jobs:manage_roles')


@login_required
@require_POST
def remove_job_skill_view(request, pk, skill_pk):
    """
    Removes a required skill from a company job role.
    """
    if not (is_company_user(request.user) or is_admin_user(request.user)):
        raise PermissionDenied("Only companies and administrators can edit role skills.")

    if is_admin_user(request.user):
        role = get_object_or_404(JobRole, pk=pk)
    else:
        role = get_object_or_404(JobRole, pk=pk, owner=request.user)

    job_skill = get_object_or_404(JobSkill, pk=skill_pk, job_role=role)
    skill_name = job_skill.skill.name
    job_skill.delete()
    messages.success(request, f"Removed skill '{skill_name}' from role.")
    return redirect('jobs:edit_role', pk=role.pk)
