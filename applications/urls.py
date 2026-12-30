from django.urls import path
from . import views

app_name = 'applications'

urlpatterns = [
    path('', views.mine_view, name='mine'),
    path('apply/<slug:slug>/', views.apply_view, name='apply'),
    path('<uuid:reference>/withdraw/', views.withdraw_view, name='withdraw'),
    path('manage/<slug:slug>/', views.employer_inbox_view, name='manage'),
    path('manage/<uuid:reference>/status/', views.employer_status_view, name='employer_status'),
    path('manage/<uuid:reference>/resume/', views.resume_download_view, name='resume_download'),
]
