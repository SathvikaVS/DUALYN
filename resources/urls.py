from django.urls import path

from . import views

app_name = "resources"

urlpatterns = [
    path("", views.recommended, name="recommended"),
    path("library/", views.LibraryView.as_view(), name="library"),
    path("my-learning/", views.my_learning, name="my_learning"),

    # For collaborators
    path("share/", views.ResourceCreateView.as_view(), name="create"),
    path("shared/", views.shared, name="shared"),

    # One resource (kept under r/ so a title can never clash with the pages above)
    path("r/<slug:slug>/", views.ResourceDetailView.as_view(), name="detail"),
    path("r/<slug:slug>/open/", views.open_resource, name="open"),
    path("r/<slug:slug>/progress/", views.set_progress, name="progress"),
    path("r/<slug:slug>/report/", views.report_resource, name="report"),
    path("r/<slug:slug>/edit/", views.ResourceUpdateView.as_view(), name="update"),
    path("r/<slug:slug>/delete/", views.ResourceDeleteView.as_view(), name="delete"),
]