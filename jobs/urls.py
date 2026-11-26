from django.urls import path
from . import views

app_name = 'jobs'

urlpatterns = [
    path('', views.student_company_roles_view, name='company_roles'),
    path('company-roles/', views.student_company_roles_view, name='company_roles_alias'),
    path('manage/', views.manage_roles_view, name='manage_roles'),
    path('manage/create/', views.create_role_view, name='create_role'),
    path('manage/<int:pk>/edit/', views.edit_role_view, name='edit_role'),
    path('manage/<int:pk>/unpublish/', views.unpublish_role_view, name='unpublish_role'),
    path('manage/<int:pk>/publish/', views.publish_role_view, name='publish_role'),
    path('manage/<int:pk>/remove-skill/<int:skill_pk>/', views.remove_job_skill_view, name='remove_job_skill'),
]
