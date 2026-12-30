from urllib.parse import urlparse
from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from collaborators.models import web_url_validator
from jobs.models import JobRole
from .models import Vacancy

MAX_OPEN_VACANCIES = 25


class VacancyForm(forms.ModelForm):
    job_role = forms.ModelChoiceField(
        queryset=JobRole.objects.order_by('title'),
        required=True,
        label='Target job role',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    apply_url = forms.URLField(
        required=False,
        validators=[web_url_validator],
        label='External application URL (optional)',
        widget=forms.URLInput(attrs={
            'class': 'form-control',
            'placeholder': 'https://careers.example.com/job/123',
        }),
        help_text='Optional if accepting applications on DUALYN. Must start with http:// or https://.',
    )
    deadline = forms.DateField(
        required=False,
        label='Application deadline (optional)',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )

    class Meta:
        model = Vacancy
        fields = (
            'title',
            'job_role',
            'employment_type',
            'work_mode',
            'experience_level',
            'location',
            'compensation',
            'description',
            'requirements',
            'accepts_applications',
            'apply_url',
            'deadline',
            'status',
        )
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'e.g., Backend Engineer Intern', 'maxlength': 150}),
            'location': forms.TextInput(attrs={'placeholder': 'e.g., Bengaluru, India or Remote', 'maxlength': 100}),
            'compensation': forms.TextInput(attrs={'placeholder': 'e.g., $25/hr or ₹6–8 LPA (optional)', 'maxlength': 100}),
            'description': forms.Textarea(attrs={'rows': 5, 'maxlength': 5000, 'placeholder': 'Role responsibilities, team context, and project impact…'}),
            'requirements': forms.Textarea(attrs={'rows': 4, 'maxlength': 3000, 'placeholder': 'Optional qualifications or preferred background…'}),
            'accepts_applications': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
        labels = {
            'title': 'Vacancy title',
            'employment_type': 'Employment type',
            'work_mode': 'Work mode',
            'experience_level': 'Experience level',
            'location': 'Location (optional)',
            'compensation': 'Compensation (optional)',
            'description': 'Description',
            'requirements': 'Requirements (optional)',
            'accepts_applications': 'Accept applications directly on DUALYN',
            'status': 'Status',
        }

    def __init__(self, *args, collaborator=None, **kwargs):
        self.collaborator = collaborator
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name == 'accepts_applications':
                continue
            existing = field.widget.attrs.get('class', '')
            if 'form-control' not in existing and 'form-select' not in existing:
                cls = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
                field.widget.attrs['class'] = f'{existing} {cls}'.strip()

    def clean_apply_url(self):
        raw_input = (self.data.get(self.add_prefix('apply_url')) or '').strip()
        if raw_input and ':' in raw_input:
            raw_scheme = raw_input.split(':', 1)[0].lower()
            if raw_scheme not in ('http', 'https'):
                raise ValidationError('Application URL must use http:// or https://.')
        value = (self.cleaned_data.get('apply_url') or '').strip()
        if value:
            scheme = urlparse(value).scheme.lower()
            if scheme not in ('http', 'https'):
                raise ValidationError('Application URL must use http:// or https://.')
            web_url_validator(value)
        return value

    def clean_deadline(self):
        deadline = self.cleaned_data.get('deadline')
        if deadline is not None and deadline < timezone.localdate():
            if not self.instance.pk or 'deadline' in self.changed_data:
                raise ValidationError('Deadline cannot be in the past.')
        return deadline

    def clean(self):
        cleaned_data = super().clean()
        apply_url = (cleaned_data.get('apply_url') or '').strip()
        accepts_applications = bool(cleaned_data.get('accepts_applications'))
        if not apply_url and not accepts_applications:
            raise ValidationError(
                'Provide either an external application URL or accept applications on DUALYN.'
            )

        new_status = cleaned_data.get('status')
        deadline = cleaned_data.get('deadline')
        collab = self.collaborator or getattr(self.instance, 'collaborator', None)

        if new_status == Vacancy.STATUS_OPEN and collab is not None:
            open_qs = Vacancy.objects.filter(
                collaborator=collab,
                status=Vacancy.STATUS_OPEN,
            )
            if self.instance.pk:
                open_qs = open_qs.exclude(pk=self.instance.pk)
            if open_qs.count() >= MAX_OPEN_VACANCIES:
                raise ValidationError(
                    f'You can have at most {MAX_OPEN_VACANCIES} open vacancies at a time.'
                )

            if (
                deadline is not None
                and deadline < timezone.localdate()
                and (not self.instance.pk or self.instance.status != Vacancy.STATUS_OPEN)
            ):
                self.add_error('status', 'Cannot open a vacancy whose deadline has passed.')

        return cleaned_data
