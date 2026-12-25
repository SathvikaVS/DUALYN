from django.urls import path
from . import views

app_name = 'vacancies'

urlpatterns = [
    path('', views.directory_view, name='directory'),
    path('manage/', views.manage_view, name='manage'),
    path('manage/new/', views.create_view, name='create'),
    path('manage/<slug:slug>/edit/', views.edit_view, name='edit'),
    path('manage/<slug:slug>/status/', views.status_view, name='status'),
    path('manage/<slug:slug>/delete/', views.delete_view, name='delete'),
    path('<slug:slug>/', views.detail_view, name='detail'),
    path('<slug:slug>/check-match/', views.check_match_view, name='check_match'),
]
