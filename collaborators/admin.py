from django.contrib import admin

from .models import CollaboratorProfile
from .services import approve_profile, reject_profile


@admin.action(description='Approve selected collaborator profiles')
def approve_profiles(modeladmin, request, queryset):
    for profile in queryset.select_related('user'):
        approve_profile(profile)


@admin.action(description='Reject selected collaborator profiles')
def reject_profiles(modeladmin, request, queryset):
    for profile in queryset.select_related('user'):
        reject_profile(profile)


@admin.register(CollaboratorProfile)
class CollaboratorProfileAdmin(admin.ModelAdmin):
    list_display = (
        'organization',
        'display_name',
        'collaborator_type',
        'status',
        'is_public',
        'user',
        'created_at',
        'approved_at',
    )
    list_filter = ('status', 'collaborator_type', 'is_public', 'created_at')
    search_fields = ('organization', 'display_name', 'headline', 'slug', 'user__username')
    readonly_fields = ('slug', 'created_at', 'updated_at', 'approved_at')
    filter_horizontal = ('focus_skills',)
    actions = [approve_profiles, reject_profiles]

    def save_model(self, request, obj, form, change):
        prev_status = None
        if change and obj.pk:
            prev_status = (
                CollaboratorProfile.objects
                .filter(pk=obj.pk)
                .values_list('status', flat=True)
                .first()
            )
        super().save_model(request, obj, form, change)
        if obj.status == CollaboratorProfile.STATUS_APPROVED and (
            not change or prev_status != CollaboratorProfile.STATUS_APPROVED
        ):
            approve_profile(obj)
        elif obj.status == CollaboratorProfile.STATUS_REJECTED and (
            not change or prev_status != CollaboratorProfile.STATUS_REJECTED
        ):
            reject_profile(obj)
