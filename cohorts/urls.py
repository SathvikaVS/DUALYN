from django.urls import path
from . import views

app_name = 'cohorts'

urlpatterns = [
    path('', views.student_cohorts_view, name='student_cohorts'),
    path('join/', views.join_cohort_view, name='join'),
    path('membership/<int:pk>/leave/', views.leave_cohort_view, name='leave'),
    path('membership/<int:pk>/toggle-share/', views.toggle_share_details_view, name='toggle_share'),
    path('professor/', views.professor_cohorts_view, name='professor_cohorts'),
    path('professor/create/', views.create_cohort_view, name='create'),
    path('professor/<int:pk>/', views.professor_cohort_dashboard_view, name='professor_dashboard'),
]
