from django.contrib import admin
from django.utils import timezone

from .models import Resource, ResourceProgress, ResourceReport, TargetRole


@admin.register(TargetRole)
class TargetRoleAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ("title", "provider_name", "resource_type", "level", "status", "open_count", "created_at")
    list_filter = ("status", "resource_type", "level")
    search_fields = ("title", "description", "provider_name", "url")
    readonly_fields = ("slug", "open_count", "reviewed_by", "reviewed_at", "created_at", "updated_at")
    filter_horizontal = ("skills", "roles")
    actions = ["approve", "reject"]

    @admin.action(description="Approve selected resources (check the link first)")
    def approve(self, request, queryset):
        queryset.update(
            status=Resource.Status.APPROVED, review_note="",
            reviewed_by=request.user, reviewed_at=timezone.now(),
        )

    @admin.action(description="Reject selected resources")
    def reject(self, request, queryset):
        queryset.update(status=Resource.Status.REJECTED, reviewed_by=request.user, reviewed_at=timezone.now())


@admin.register(ResourceReport)
class ResourceReportAdmin(admin.ModelAdmin):
    list_display = ("resource", "reporter", "reason", "resolved", "created_at")
    list_filter = ("resolved",)
    actions = ["mark_resolved"]

    @admin.action(description="Mark selected reports as resolved")
    def mark_resolved(self, request, queryset):
        queryset.update(resolved=True)


@admin.register(ResourceProgress)
class ResourceProgressAdmin(admin.ModelAdmin):
    list_display = ("user", "resource", "state", "updated_at")
    list_filter = ("state",)