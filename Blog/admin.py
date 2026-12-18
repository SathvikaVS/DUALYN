from django.contrib import admin

from .models import Comment, Post, Report, SavedJobFilter, Tag


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = ("title", "author", "post_type", "status", "is_pinned", "views_count", "created_at")
    list_filter = ("post_type", "status", "is_pinned")
    search_fields = ("title", "body", "author__username", "company_name")
    readonly_fields = ("slug", "views_count", "created_at", "updated_at")
    actions = ["publish_posts", "hide_posts"]

    @admin.action(description="Publish selected posts")
    def publish_posts(self, request, queryset):
        queryset.update(status=Post.Status.PUBLISHED)

    @admin.action(description="Hide selected posts (set to draft)")
    def hide_posts(self, request, queryset):
        queryset.update(status=Post.Status.DRAFT)


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("author", "post", "created_at")
    search_fields = ("body", "author__username")


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("post", "reporter", "reason", "resolved", "created_at")
    list_filter = ("resolved",)
    actions = ["mark_resolved"]

    @admin.action(description="Mark selected reports as resolved")
    def mark_resolved(self, request, queryset):
        queryset.update(resolved=True)


@admin.register(SavedJobFilter)
class SavedJobFilterAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "created_at")