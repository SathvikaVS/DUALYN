from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Feedback(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='feedback_entries')
    title = models.CharField(max_length=120)
    message = models.TextField(max_length=2000)
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.title} ({self.rating}/5)'


class RecommendationRating(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='recommendation_ratings')
    roadmap_item = models.ForeignKey('recommendations.RoadmapItem', on_delete=models.CASCADE, related_name='ratings')
    helpful = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('student', 'roadmap_item')

    def __str__(self):
        status = 'Helpful' if self.helpful else 'Not helpful'
        return f'{self.student.username} → {self.roadmap_item} ({status})'