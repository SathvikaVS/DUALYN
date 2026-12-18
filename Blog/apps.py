from django.apps import AppConfig


class BlogConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "Blog"
    label = "blog"
    verbose_name = "Community blog"