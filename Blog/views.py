from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db import IntegrityError
from django.db.models import Count, F, Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from . import analytics
from .forms import CommentForm, JobFilterForm, PostForm, ReportForm
from .models import Comment, Post, Report, SavedJobFilter, Tag

PUBLISHED = Post.Status.PUBLISHED
MAX_SAVED_FILTERS = 10


def _back(request, fallback):
    """Go back to the page the user came from, but only if it is on our own site."""
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(target)
    return redirect(fallback)


class PostListView(ListView):
    model = Post
    template_name = "blog/post_list.html"
    context_object_name = "posts"
    paginate_by = 10

    def get_queryset(self):
        request, user = self.request, self.request.user
        qs = (
            Post.objects.select_related("author")
            .prefetch_related("tags")
            .annotate(
                like_count=Count("likes", distinct=True),
                comment_count=Count("comments", distinct=True),
            )
        )
        if request.GET.get("mine") == "1" and user.is_authenticated:
            qs = qs.filter(author=user)  # includes the user's own drafts
        elif request.GET.get("saved") == "1" and user.is_authenticated:
            qs = qs.filter(status=PUBLISHED, bookmarks=user)
        else:
            qs = qs.filter(status=PUBLISHED)

        post_type = request.GET.get("type", "")
        if post_type in Post.PostType.values:
            qs = qs.filter(post_type=post_type)

        tag = request.GET.get("tag", "")
        if tag:
            qs = qs.filter(tags__slug=tag)

        search = request.GET.get("q", "").strip()[:100]
        if search:
            qs = qs.filter(
                Q(title__icontains=search) | Q(body__icontains=search)
                | Q(company_name__icontains=search) | Q(tags__name__icontains=search)
            ).distinct()

        if request.GET.get("sort") == "popular":
            return qs.order_by("-like_count", "-created_at")
        return qs.order_by("-is_pinned", "-created_at")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        today = timezone.localdate()
        params = self.request.GET.copy()
        params.pop("page", None)
        ctx.update(
            post_types=Post.PostType.choices,
            active_type=self.request.GET.get("type", ""),
            search=self.request.GET.get("q", ""),
            sort=self.request.GET.get("sort", ""),
            querystring=params.urlencode(),
            popular_tags=Tag.objects.annotate(n=Count("posts", filter=Q(posts__status=PUBLISHED)))
            .filter(n__gt=0).order_by("-n", "name")[:12],
            upcoming=Post.objects.filter(status=PUBLISHED, post_type=Post.PostType.OPPORTUNITY)
            .filter(Q(deadline__gte=today) | Q(deadline__isnull=True))
            .select_related("author")
            .order_by(F("deadline").asc(nulls_last=True), "-created_at")[:5],
        )
        return ctx


class PostDetailView(DetailView):
    model = Post
    template_name = "blog/post_detail.html"
    context_object_name = "post"

    def get_object(self, queryset=None):
        post = get_object_or_404(
            Post.objects.select_related("author").prefetch_related("tags"),
            slug=self.kwargs["slug"],
        )
        if not post.is_published and post.author_id != self.request.user.id:
            raise Http404  # drafts are private
        if post.is_published:
            viewed = self.request.session.get("blog_viewed", [])
            if post.pk not in viewed:  # count one view per visitor session
                Post.objects.filter(pk=post.pk).update(views_count=F("views_count") + 1)
                post.views_count += 1
                self.request.session["blog_viewed"] = (viewed + [post.pk])[-200:]
        return post

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        post, user = self.object, self.request.user
        replies = Comment.objects.select_related("author").order_by("created_at")
        ctx["comments"] = (
            post.comments.filter(parent__isnull=True)
            .select_related("author")
            .prefetch_related(Prefetch("replies", queryset=replies))
        )
        ctx["comment_count"] = post.comments.count()
        ctx["like_count"] = post.likes.count()
        ctx["liked"] = user.is_authenticated and post.likes.filter(pk=user.pk).exists()
        ctx["bookmarked"] = user.is_authenticated and post.bookmarks.filter(pk=user.pk).exists()
        ctx["is_author"] = user.is_authenticated and post.author_id == user.id
        ctx["can_moderate"] = user.is_authenticated and user.is_staff
        ctx["today"] = timezone.localdate()
        ctx["comment_form"] = CommentForm()
        ctx["report_form"] = ReportForm()
        ctx["related"] = (
            Post.objects.filter(status=PUBLISHED, post_type=post.post_type)
            .exclude(pk=post.pk).select_related("author")[:4]
        )
        return ctx


class PostCreateView(LoginRequiredMixin, CreateView):
    model = Post
    form_class = PostForm
    template_name = "blog/post_form.html"

    def get_initial(self):
        initial = super().get_initial()
        wanted = self.request.GET.get("type", "")
        if wanted in Post.PostType.values:
            initial["post_type"] = wanted
        return initial

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.instance.author = self.request.user
        response = super().form_valid(form)
        messages.success(self.request, "Your post is saved.")
        return response


class PostUpdateView(LoginRequiredMixin, UserPassesTestMixin, UpdateView):
    model = Post
    form_class = PostForm
    template_name = "blog/post_form.html"

    def test_func(self):
        return self.get_object().author_id == self.request.user.id

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Your changes are saved.")
        return response


class PostDeleteView(LoginRequiredMixin, UserPassesTestMixin, DeleteView):
    model = Post
    template_name = "blog/post_confirm_delete.html"
    success_url = reverse_lazy("blog:post_list")

    def test_func(self):
        post = self.get_object()
        return post.author_id == self.request.user.id or self.request.user.is_staff

    def form_valid(self, form):
        messages.success(self.request, "The post is deleted.")
        return super().form_valid(form)


# --------------------------------------------------------------------------
# Small actions: like, save, comment, report
# --------------------------------------------------------------------------
def _toggle(manager, user):
    if manager.filter(pk=user.pk).exists():
        manager.remove(user)
    else:
        manager.add(user)


@login_required
@require_POST
def toggle_like(request, slug):
    post = get_object_or_404(Post, slug=slug, status=PUBLISHED)
    _toggle(post.likes, request.user)
    return _back(request, post.get_absolute_url())


@login_required
@require_POST
def toggle_bookmark(request, slug):
    post = get_object_or_404(Post, slug=slug, status=PUBLISHED)
    _toggle(post.bookmarks, request.user)
    return _back(request, post.get_absolute_url())


@login_required
@require_POST
def add_comment(request, slug):
    post = get_object_or_404(Post, slug=slug, status=PUBLISHED)
    form = CommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.post, comment.author = post, request.user
        parent_id = request.POST.get("parent", "")
        if parent_id.isdigit():
            parent = Comment.objects.filter(pk=int(parent_id), post=post).first()
            if parent:
                comment.parent = parent.parent or parent  # replies stay one level deep
        comment.save()
        messages.success(request, "Your comment is added.")
    else:
        messages.error(request, "A comment cannot be empty or longer than 2000 characters.")
    return redirect(f"{post.get_absolute_url()}#comments")


@login_required
@require_POST
def delete_comment(request, pk):
    comment = get_object_or_404(Comment.objects.select_related("post"), pk=pk)
    user = request.user
    if user.id not in (comment.author_id, comment.post.author_id) and not user.is_staff:
        raise Http404
    post_url = comment.post.get_absolute_url()
    comment.delete()
    messages.success(request, "The comment is deleted.")
    return redirect(f"{post_url}#comments")


@login_required
@require_POST
def report_post(request, slug):
    post = get_object_or_404(Post, slug=slug, status=PUBLISHED)
    form = ReportForm(request.POST)
    if post.author_id == request.user.id:
        messages.error(request, "You cannot report your own post.")
    elif form.is_valid():
        try:
            Report.objects.create(post=post, reporter=request.user, reason=form.cleaned_data["reason"])
            messages.success(request, "Thank you. The admins will review this post.")
        except IntegrityError:
            messages.info(request, "You already reported this post.")
    else:
        messages.error(request, "Please say briefly what is wrong with the post.")
    return redirect(post.get_absolute_url())


def _series(items):
    return {"labels": [i["label"] for i in items], "values": [i["count"] for i in items]}


@login_required
def job_analytics(request):
    context = {"saved_filters": SavedJobFilter.objects.filter(user=request.user)[:MAX_SAVED_FILTERS]}
    try:
        analytics.get_job_model()
        analytics.get_skill_model()
    except LookupError:
        context["jobs_missing"] = True
        return render(request, "blog/job_analytics.html", context)

    form = JobFilterForm(request.GET or None)
    cleaned = {}
    if form.is_bound:
        if form.is_valid():
            cleaned = form.cleaned_data
        else:
            messages.warning(request, "Some filters were not valid, so they were ignored.")

    jobs = analytics.filter_jobs(cleaned)
    data = analytics.build_analytics(jobs)
    chart_data = {
        "skills": _series(data["skills"]),
        "locations": _series(data["locations"]),
        "companies": _series(data["companies"]),
        "job_types": _series(data["job_types"]),
        "levels": _series(data["levels"]),
        "trend": _series(data["trend"]),
    }
    used = [k for k, v in cleaned.items() if v and k != "skill_match"]
    context.update(
        form=form,
        data=data,
        chart_data=chart_data,
        recent_jobs=analytics.order_recent(jobs)[:10],
        filters_used=len(used),
        current_query=analytics.clean_query_string(request.GET.urlencode()),
    )
    return render(request, "blog/job_analytics.html", context)


@login_required
@require_POST
def save_job_filter(request):
    name = request.POST.get("name", "").strip()[:60]
    query = analytics.clean_query_string(request.POST.get("query_string", ""))
    if not name:
        messages.error(request, "Give the filter a name so you can find it later.")
    elif SavedJobFilter.objects.filter(user=request.user).count() >= MAX_SAVED_FILTERS:
        messages.error(request, f"You can save up to {MAX_SAVED_FILTERS} filters. Delete one first.")
    else:
        SavedJobFilter.objects.create(user=request.user, name=name, query_string=query)
        messages.success(request, "Filter saved.")
    base = reverse("blog:job_analytics")
    return redirect(f"{base}?{query}" if query else base)


@login_required
@require_POST
def delete_saved_filter(request, pk):
    saved = get_object_or_404(SavedJobFilter, pk=pk, user=request.user)
    saved.delete()
    messages.success(request, "Saved filter deleted.")
    return redirect("blog:job_analytics")