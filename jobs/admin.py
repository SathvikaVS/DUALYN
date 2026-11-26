from django.contrib import admin
from .models import JobRole, JobSkill


class JobSkillInline(admin.TabularInline):
    model = JobSkill
    extra = 1
    autocomplete_fields = ['skill']


@admin.register(JobRole)
class JobRoleAdmin(admin.ModelAdmin):
    list_display = ('title', 'owner', 'is_published', 'skill_count')
    list_filter = ('is_published',)
    search_fields = ('title', 'owner__username')
    inlines = [JobSkillInline]

    def skill_count(self, obj):
        return obj.job_skills.count()
    skill_count.short_description = 'Required Skills'


@admin.register(JobSkill)
class JobSkillAdmin(admin.ModelAdmin):
    list_display = ('job_role', 'skill', 'importance_weight', 'required_level', 'is_fundamental')
    list_filter = ('importance_weight', 'is_fundamental')
    search_fields = ('job_role__title', 'skill__name')
