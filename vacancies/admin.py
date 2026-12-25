from django.contrib import admin

from .models import Vacancy


@admin.action(description='Hide selected vacancies from directory')
def hide_vacancies(modeladmin, request, queryset):
    queryset.update(admin_hidden=True)


@admin.action(description='Restore selected vacancies to directory')
def restore_vacancies(modeladmin, request, queryset):
    queryset.update(admin_hidden=False)


@admin.register(Vacancy)
class VacancyAdmin(admin.ModelAdmin):
    list_display = (
        'title',
        'collaborator',
        'job_role',
        'employment_type',
        'work_mode',
        'status',
        'admin_hidden',
        'deadline',
        'published_at',
    )
    list_filter = (
        'status',
        'admin_hidden',
        'employment_type',
        'work_mode',
        'experience_level',
    )
    search_fields = (
        'title',
        'slug',
        'location',
        'collaborator__organization',
        'job_role__title',
    )
    readonly_fields = ('slug', 'created_at', 'updated_at', 'published_at')
    actions = [hide_vacancies, restore_vacancies]
