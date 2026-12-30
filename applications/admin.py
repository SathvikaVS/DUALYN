from django.contrib import admin

from .models import Application


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = (
        'reference',
        'vacancy_title',
        'organization',
        'status',
        'share_match',
        'match_score',
        'applied_at',
    )
    list_filter = ('status', 'share_match', 'applied_at')
    search_fields = (
        'reference',
        'vacancy_title',
        'organization',
        'applicant_name',
        'student__username',
    )
    readonly_fields = [field.name for field in Application._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
