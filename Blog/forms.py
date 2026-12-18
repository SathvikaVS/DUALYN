import re

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from . import analytics
from .models import Comment, Post, Report

MAX_TAGS = 5


class PostForm(forms.ModelForm):
    tags_text = forms.CharField(
        required=False,
        max_length=200,
        label="Tags",
        help_text="Separate with commas, up to 5. Example: internship, python, interview",
    )

    class Meta:
        model = Post
        fields = [
            "title", "post_type", "body", "company_name", "location",
            "apply_link", "deadline", "status",
        ]
        labels = {
            "post_type": "What are you sharing?",
            "body": "Your post",
            "company_name": "Company or organisation",
            "apply_link": "Apply link",
        }
        help_texts = {
            "company_name": "Needed for opportunities. Helpful for interview and application posts.",
            "apply_link": "Where students should apply (opportunities and applications).",
            "deadline": "Last date to apply, if there is one.",
            "status": "Drafts are visible only to you.",
        }
        widgets = {
            "body": forms.Textarea(attrs={"rows": 12}),
            "deadline": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        from .permissions import can_post_opportunity

        if not can_post_opportunity(user):
            self.fields["post_type"].choices = [
                c for c in Post.PostType.choices if c[0] != Post.PostType.OPPORTUNITY
            ]
        if self.instance.pk:
            self.fields["tags_text"].initial = ", ".join(t.name for t in self.instance.tags.all())
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "blog-input")

    def clean_tags_text(self):
        names = []
        for part in self.cleaned_data.get("tags_text", "").split(","):
            name = re.sub(r"\s+", " ", part).strip().lower()
            if not name:
                continue
            if len(name) > 40:
                raise ValidationError("Each tag must be 40 characters or fewer.")
            if name not in names:
                names.append(name)
        if len(names) > MAX_TAGS:
            raise ValidationError(f"Use at most {MAX_TAGS} tags.")
        return names

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("post_type") == Post.PostType.OPPORTUNITY and not cleaned.get("company_name"):
            self.add_error("company_name", "Add the company or organisation for this opportunity.")
        deadline = cleaned.get("deadline")
        if deadline and deadline < timezone.localdate() and (not self.instance.pk or "deadline" in self.changed_data):
            self.add_error("deadline", "The deadline is already in the past.")
        return cleaned

    def save(self, commit=True):
        from .models import Tag

        post = super().save(commit=commit)
        if commit:
            tags = [Tag.objects.get_or_create(name=n)[0] for n in self.cleaned_data["tags_text"]]
            post.tags.set(tags)
        return post


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ["body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 3, "class": "blog-input", "placeholder": "Write a comment"})}
        labels = {"body": ""}


class ReportForm(forms.ModelForm):
    class Meta:
        model = Report
        fields = ["reason"]
        widgets = {"reason": forms.TextInput(attrs={"class": "blog-input", "placeholder": "What is wrong with this post?"})}
        labels = {"reason": ""}


PERIOD_CHOICES = [
    ("", "Any time"),
    ("30", "Last 30 days"),
    ("90", "Last 3 months"),
    ("180", "Last 6 months"),
    ("365", "Last 12 months"),
]


class JobFilterForm(forms.Form):
    keyword = forms.CharField(required=False, max_length=100, label="Job title or company")
    location = forms.CharField(required=False, max_length=100)
    job_type = forms.ChoiceField(required=False, label="Job type")
    experience_level = forms.ChoiceField(required=False, label="Experience level")
    skills = forms.ModelMultipleChoiceField(queryset=None, required=False)
    skill_match = forms.ChoiceField(
        required=False,
        label="Skill matching",
        choices=[("any", "Jobs that need any of these skills"), ("all", "Jobs that need all of these skills")],
    )
    period = forms.ChoiceField(required=False, choices=PERIOD_CHOICES, label="Posted")
    min_salary = forms.IntegerField(required=False, min_value=0, label="Minimum salary")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["job_type"].choices = [("", "Any")] + [(v, v) for v in analytics.distinct_values("job_type")]
        self.fields["experience_level"].choices = [("", "Any")] + [
            (v, v) for v in analytics.distinct_values("experience")
        ]
        self.fields["skills"].queryset = analytics.get_skill_model().objects.all()
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "blog-input")