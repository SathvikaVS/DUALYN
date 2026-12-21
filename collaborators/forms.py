from urllib.parse import urlparse
from django import forms
from django.core.exceptions import ValidationError

from skills.models import Skill
from .models import CollaboratorProfile, http_https_url_validator

MAX_FOCUS_SKILLS = 12


class _BaseCollaboratorForm(forms.ModelForm):
    focus_skills = forms.ModelMultipleChoiceField(
        queryset=Skill.objects.order_by('name'),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label='Focus skills (up to 12)',
    )
    website = forms.URLField(
        required=False,
        validators=[http_https_url_validator],
        widget=forms.URLInput(attrs={
            'class': 'form-control',
            'placeholder': 'https://example.org',
        }),
        help_text='Optional. Must start with http:// or https://.',
    )

    def _apply_control_classes(self):
        for name, field in self.fields.items():
            if name in ('focus_skills', 'is_public'):
                continue
            existing = field.widget.attrs.get('class', '')
            if 'form-control' not in existing and 'form-select' not in existing:
                cls = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
                field.widget.attrs['class'] = f'{existing} {cls}'.strip()

    def clean_website(self):
        raw_input = (self.data.get(self.add_prefix('website')) or '').strip()
        if raw_input and ':' in raw_input:
            raw_scheme = raw_input.split(':', 1)[0].lower()
            if raw_scheme not in ('http', 'https'):
                raise ValidationError('Website URL must use http:// or https://.')
        value = (self.cleaned_data.get('website') or '').strip()
        if value:
            scheme = urlparse(value).scheme.lower()
            if scheme not in ('http', 'https'):
                raise ValidationError('Website URL must use http:// or https://.')
            http_https_url_validator(value)
        return value

    def clean_focus_skills(self):
        skills = self.cleaned_data.get('focus_skills')
        if skills and skills.count() > MAX_FOCUS_SKILLS:
            raise ValidationError(f'Please select at most {MAX_FOCUS_SKILLS} focus skills.')
        return skills


class ApplicationForm(_BaseCollaboratorForm):
    class Meta:
        model = CollaboratorProfile
        fields = (
            'collaborator_type',
            'organization',
            'display_name',
            'headline',
            'about',
            'website',
            'location',
            'focus_skills',
        )
        widgets = {
            'organization': forms.TextInput(attrs={'placeholder': 'e.g., Acme Engineering or MIT CSAIL', 'maxlength': 150}),
            'display_name': forms.TextInput(attrs={'placeholder': 'Public name or team name', 'maxlength': 100}),
            'headline': forms.TextInput(attrs={'placeholder': 'Short summary of your mentoring, research, or hiring focus', 'maxlength': 160}),
            'about': forms.Textarea(attrs={'rows': 4, 'maxlength': 2000, 'placeholder': 'Optional background, programs, or how you collaborate with students…'}),
            'location': forms.TextInput(attrs={'placeholder': 'e.g., Boston, MA or Remote', 'maxlength': 100}),
        }
        labels = {
            'collaborator_type': 'Collaborator type',
            'organization': 'Company or institution',
            'display_name': 'Display name',
            'headline': 'Short headline',
            'about': 'About (optional)',
            'location': 'Location (optional)',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_control_classes()


class ProfileForm(_BaseCollaboratorForm):
    class Meta:
        model = CollaboratorProfile
        fields = (
            'display_name',
            'headline',
            'about',
            'website',
            'location',
            'focus_skills',
            'is_public',
        )
        widgets = {
            'display_name': forms.TextInput(attrs={'maxlength': 100}),
            'headline': forms.TextInput(attrs={'maxlength': 160}),
            'about': forms.Textarea(attrs={'rows': 4, 'maxlength': 2000}),
            'location': forms.TextInput(attrs={'maxlength': 100}),
            'is_public': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
        labels = {
            'display_name': 'Display name',
            'headline': 'Short headline',
            'about': 'About (optional)',
            'location': 'Location (optional)',
            'is_public': 'Show my profile in the public directory once approved',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_control_classes()
