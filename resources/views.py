from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db.models import F, Q
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from . import integrations, matching
from .forms import ReportForm, ResourceForm
from .models import Resource, ResourceProgress, ResourceReport, TargetRole

APPROVED = Resource.Status.APPROVED


def _approved():
    return Resource.objects.filter(status=APPROVED).prefetch_related("skills", "roles")


class CollaboratorRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        return integrations.is_collaborator(self.request.user)


# --------------------------------------------------------------------------
# For students
# --------------------------------------------------------------------------
@login_required
def recommended(request):
    items, personalised = matching.recommend(request.user)
    ctx = integrations.get_student_context(request.user)
    return render(request, "resources/recommended.html", {
        "resources": items,
        "personalised": personalised,
        "roles": ctx.roles,
        "gap_count": len(ctx.gap_skill_ids),
        "has_profile": ctx.has_profile,
    })


class LibraryView(LoginRequiredMixin, ListView):
    template_name = "resources/library.html"
    context_object_name = "resources"
    paginate_by = 12

    def get_queryset(self):
        g = self.request.GET
        qs = _approved()
        name_field = integrations.SKILL_NAME_FIELD

        q = g.get("q", "").strip()[:100]
        if q:
            qs = qs.filter(
                Q(title__icontains=q) | Q(description__icontains=q) | Q(provider_name__icontains=q)
                | Q(**{f"skills__{name_field}__icontains": q})
            ).distinct()
        if g.get("type") in Resource.Type.values:
            qs = qs.filter(resource_type=g["type"])
        if g.get("level") in Resource.Level.values:
            qs = qs.filter(level=g["level"])
        if g.get("skill", "").isdigit():
            qs = qs.filter(skills__pk=int(g["skill"]))
        if g.get("role"):
            qs = qs.filter(roles__slug=g["role"])
        if g.get("sort") == "popular":
            return qs.order_by("-open_count", "-created_at")
        return qs.order_by("-created_at")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop("page", None)
        Skill = integrations.get_skill_model()
        ctx.update(
            types=Resource.Type.choices,
            levels=Resource.Level.choices,
            skill_choices=Skill.objects.filter(resources__status=APPROVED).distinct(),
            role_choices=TargetRole.objects.filter(resources__status=APPROVED).distinct(),
            can_share_resources=integrations.is_collaborator(self.request.user),
            g=self.request.GET,
            querystring=params.urlencode(),
        )
        return ctx


class ResourceDetailView(LoginRequiredMixin, DetailView):
    model = Resource
    template_name = "resources/detail.html"
    context_object_name = "resource"

    def get_object(self, queryset=None):
        res = get_object_or_404(Resource.objects.prefetch_related("skills", "roles"), slug=self.kwargs["slug"])
        user = self.request.user
        if not res.is_approved and res.provider_id != user.id and not user.is_staff:
            raise Http404  # pending and rejected items are private
        return res

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        res, user = self.object, self.request.user
        progress = ResourceProgress.objects.filter(user=user, resource=res).first()
        ctx.update(
            progress=progress.state if progress else "",
            states=ResourceProgress.State.choices,
            is_provider=res.provider_id == user.id,
            report_form=ReportForm(),
            related=_approved().filter(skills__in=res.skills.all()).exclude(pk=res.pk).distinct()[:4],
        )
        return ctx


@login_required
@require_POST
def open_resource(request, slug):
    """Count the click, then send the student to the free link."""
    res = get_object_or_404(Resource, slug=slug, status=APPROVED)
    Resource.objects.filter(pk=res.pk).update(open_count=F("open_count") + 1)
    ResourceProgress.objects.get_or_create(
        user=request.user, resource=res, defaults={"state": ResourceProgress.State.IN_PROGRESS}
    )
    return HttpResponseRedirect(res.url)


@login_required
@require_POST
def set_progress(request, slug):
    res = get_object_or_404(Resource, slug=slug, status=APPROVED)
    state = request.POST.get("state", "")
    if state == "remove":
        ResourceProgress.objects.filter(user=request.user, resource=res).delete()
    elif state in ResourceProgress.State.values:
        ResourceProgress.objects.update_or_create(user=request.user, resource=res, defaults={"state": state})
    else:
        messages.error(request, "That choice is not valid.")
    return redirect(res.get_absolute_url())


@login_required
def my_learning(request):
    rows = ResourceProgress.objects.filter(user=request.user).select_related("resource")
    groups = {
        state: [r.resource for r in rows if r.state == state and r.resource.is_approved]
        for state in ResourceProgress.State.values
    }
    return render(request, "resources/my_learning.html", {
        "in_progress": groups["in_progress"],
        "saved": groups["saved"],
        "completed": groups["completed"],
    })


@login_required
@require_POST
def report_resource(request, slug):
    res = get_object_or_404(Resource, slug=slug, status=APPROVED)
    form = ReportForm(request.POST)
    if res.provider_id == request.user.id:
        messages.error(request, "You cannot report your own resource.")
    elif form.is_valid():
        _, created = ResourceReport.objects.get_or_create(
            resource=res, reporter=request.user, defaults={"reason": form.cleaned_data["reason"]}
        )
        if created:
            messages.success(request, "Thank you. The admins will check this resource.")
        else:
            messages.info(request, "You already reported this resource.")
    else:
        messages.error(request, "Please say briefly what is wrong.")
    return redirect(res.get_absolute_url())


# --------------------------------------------------------------------------
# For collaborators
# --------------------------------------------------------------------------
class ResourceCreateView(CollaboratorRequiredMixin, CreateView):
    model = Resource
    form_class = ResourceForm
    template_name = "resources/form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.instance.provider = self.request.user
        form.instance.status = Resource.Status.PENDING
        response = super().form_valid(form)
        messages.success(self.request, "Thank you. Your resource is sent for review and will show once approved.")
        return response

    def get_success_url(self):
        return reverse("resources:shared")


class ResourceUpdateView(CollaboratorRequiredMixin, UpdateView):
    model = Resource
    form_class = ResourceForm
    template_name = "resources/form.html"

    def get_queryset(self):
        return Resource.objects.filter(provider=self.request.user)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        # Any edit goes back to review, so an approved link cannot be swapped silently.
        form.instance.status = Resource.Status.PENDING
        form.instance.review_note = ""
        form.instance.reviewed_by = None
        form.instance.reviewed_at = None
        response = super().form_valid(form)
        messages.success(self.request, "Your changes are saved and sent for review again.")
        return response

    def get_success_url(self):
        return reverse("resources:shared")


class ResourceDeleteView(CollaboratorRequiredMixin, DeleteView):
    model = Resource
    template_name = "resources/confirm_delete.html"
    success_url = reverse_lazy("resources:shared")

    def get_queryset(self):
        return Resource.objects.filter(provider=self.request.user)


@login_required
def shared(request):
    if not integrations.is_collaborator(request.user):
        raise Http404
    mine = Resource.objects.filter(provider=request.user).prefetch_related("skills")
    return render(request, "resources/shared.html", {"resources": mine})