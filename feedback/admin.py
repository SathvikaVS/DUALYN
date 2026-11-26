from django.contrib import admin
from .models import Feedback, RecommendationRating


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ('title', 'user', 'rating', 'created_at')
    list_filter = ('rating', 'created_at')
    search_fields = ('title', 'message', 'user__username', 'user__email')
    readonly_fields = ('created_at',)


@admin.register(RecommendationRating)
class RecommendationRatingAdmin(admin.ModelAdmin):
    list_display = ('student', 'roadmap_item', 'helpful', 'created_at', 'updated_at')
    list_filter = ('helpful', 'created_at')
    search_fields = ('student__username', 'roadmap_item__skill_gap__skill__name', 'roadmap_item__task_idea')
    readonly_fields = ('created_at', 'updated_at')