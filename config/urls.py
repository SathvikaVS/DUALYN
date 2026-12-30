"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
import re
from django.contrib import admin
from django.http import Http404
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static
from core.views import dashboard_view
from analysis.views import public_share_view
from feedback.views import recommendation_triage_view


def block_resume_media_view(request, *args, **kwargs):
    raise Http404('Not found')


_media_prefix = settings.MEDIA_URL.lstrip('/')


urlpatterns = [
    re_path(rf'^{re.escape(_media_prefix)}resumes(?:/.*)?$', block_resume_media_view),
    path('', dashboard_view, name='dashboard'),
    path('share/<str:token>/', public_share_view, name='public_share'),
    path('triage/', recommendation_triage_view, name='triage'),
    path('admin/', admin.site.urls),
    path('students/', include('students.urls')),
    path('resumes/', include('resumes.urls')),
    path('skills/', include('skills.urls')),
    path('analysis/', include('analysis.urls')),
    path('accounts/', include('accounts.urls')),
    path('feedback/', include('feedback.urls')),
    path('jobs/', include('jobs.urls')),
    path('cohorts/', include('cohorts.urls')),
    path('collaborators/', include('collaborators.urls')),
    path('vacancies/', include('vacancies.urls')),
    path('applications/', include('applications.urls')),
    path('blog/', include('Blog.urls')),
    path('resources/', include('resources.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)