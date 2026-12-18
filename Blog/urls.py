from django.urls import path

from . import views

app_name = "blog"

urlpatterns = [
    path("", views.PostListView.as_view(), name="post_list"),
    path("new/", views.PostCreateView.as_view(), name="post_create"),

    # Job market analytics
    path("analytics/", views.job_analytics, name="job_analytics"),
    path("analytics/save/", views.save_job_filter, name="save_job_filter"),
    path("analytics/saved/<int:pk>/delete/", views.delete_saved_filter, name="delete_saved_filter"),

    # Posts
    path("post/<slug:slug>/", views.PostDetailView.as_view(), name="post_detail"),
    path("post/<slug:slug>/edit/", views.PostUpdateView.as_view(), name="post_update"),
    path("post/<slug:slug>/delete/", views.PostDeleteView.as_view(), name="post_delete"),
    path("post/<slug:slug>/like/", views.toggle_like, name="toggle_like"),
    path("post/<slug:slug>/bookmark/", views.toggle_bookmark, name="toggle_bookmark"),
    path("post/<slug:slug>/comment/", views.add_comment, name="add_comment"),
    path("post/<slug:slug>/report/", views.report_post, name="report_post"),
    path("comment/<int:pk>/delete/", views.delete_comment, name="delete_comment"),
]