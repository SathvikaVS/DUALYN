from django.urls import path
from . import views

app_name = 'collaborators'

urlpatterns = [
    path('', views.directory_view, name='directory'),
    path('join/', views.apply_view, name='apply'),
    path('me/', views.workspace_view, name='workspace'),
    path('me/edit/', views.edit_view, name='edit'),
    path('me/withdraw/', views.withdraw_view, name='withdraw'),
    path('<slug:slug>/', views.detail_view, name='detail'),
]
