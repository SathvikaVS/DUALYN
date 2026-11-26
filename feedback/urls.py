from django.urls import path

from . import views

app_name = 'feedback'

urlpatterns = [
    path('', views.submit_feedback_view, name='submit'),
    path('rate/<int:item_id>/', views.rate_roadmap_item_view, name='rate_recommendation'),
    path('rate-item/<int:item_id>/', views.rate_roadmap_item_view, name='rate'),
    path('triage/', views.recommendation_triage_view, name='triage'),
]
