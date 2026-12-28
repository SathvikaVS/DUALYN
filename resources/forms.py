import re

from django import forms
from django.core.exceptions import ValidationError

from . import integrations
from .models import Resource, ResourceReport, TargetRole

MAX_SKILLS = 8
MAX_ROLES = 5


class ResourceForm(forms.ModelForm):
    roles_text = forms.CharField(
        required=False,
        max_length=300,
        label="Job roles it helps with",
        help_text="Separate with commas, up to 5. Example: backend developer, data analyst",
    )

    class Meta:
        model = Resource
        fields = [
            "title", "resource_type", "description", "url", "level",
            "skills", "roles_text", "estimated_hours", "provider_name",
        ]
        labels = {"resource_type": "What kind of resource is it?", "url": "Free link",
                  "estimated_hours": "Time needed (hours)", "skills": "Skills it teaches"}
        help_texts = {
            "skills": "Hold Ctrl (or Cmd) to pick more than one. Choose 1 to 8.",
            "description": "Explain what students will learn and how to use it. At least 30 characters.",
            "url": "Only share resources that are free to open.",
        }
        widgets = {"description": forms.Textarea(attrs={"rows": 7})}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["roles_text"].initial = ", ".join(r.name for r in self.instance.roles.all())
        elif user is not None:
            self.fields["provider_name"].initial = integrations.get_provider_name(user)
        for f in self.fields.values():
            f.widget.attrs.setdefault("class", "res-input")

    def clean_url(self):
        url = self.cleaned_data["url"].strip()
        duplicate = Resource.objects.filter(url__iexact=url).exclude(pk=self.instance.pk).exists()
        if duplicate:
            raise ValidationError("This link has already been shared.")
        return url

    def clean_description(self):
        text = self.cleaned_data["description"].strip()
        if len(text) < 30:
            raise ValidationError("Please write at least 30 characters so students know what this is.")
        return text

    def clean_skills(self):
        skills = self.cleaned_data["skills"]
        if not 1 <= len(skills) <= MAX_SKILLS:
            raise ValidationError(f"Choose between 1 and {MAX_SKILLS} skills.")
        return skills

    def clean_roles_text(self):
        names = []
        for part in self.cleaned_data.get("roles_text", "").split(","):
            name = re.sub(r"\s+", " ", part).strip().lower()
            if not name:
                continue
            if len(name) > 60:
                raise ValidationError("Each role must be 60 characters or fewer.")
            if name not in names:
                names.append(name)
        if len(names) > MAX_ROLES:
            raise ValidationError(f"Use at most {MAX_ROLES} roles.")
        return names

    def save(self, commit=True):
        resource = super().save(commit=commit)
        if commit:
            roles = [TargetRole.objects.get_or_create(name=n)[0] for n in self.cleaned_data["roles_text"]]
            resource.roles.set(roles)
        return resource


class ReportForm(forms.ModelForm):
    class Meta:
        model = ResourceReport
        fields = ["reason"]
        labels = {"reason": ""}
        widgets = {"reason": forms.TextInput(attrs={"class": "res-input", "placeholder": "What is wrong? Broken link, not free, wrong topic..."})}