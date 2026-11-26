from django.contrib import admin
from .models import Cohort, CohortMembership


@admin.register(Cohort)
class CohortAdmin(admin.ModelAdmin):
    list_display = ('name', 'professor', 'join_code', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('name', 'join_code', 'professor__username')
    readonly_fields = ('created_at',)


@admin.register(CohortMembership)
class CohortMembershipAdmin(admin.ModelAdmin):
    list_display = ('cohort', 'student', 'share_details', 'joined_at')
    list_filter = ('share_details', 'joined_at', 'cohort')
    search_fields = ('student__username', 'cohort__name', 'cohort__join_code')
    readonly_fields = ('joined_at',)
