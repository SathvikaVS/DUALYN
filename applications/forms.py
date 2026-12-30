from django import forms
from django.core.exceptions import ValidationError

from analysis.models import SkillAnalysis
from resumes.models import Resume
from .models import Application


class ApplicationForm(forms.ModelForm):
    resume = forms.ModelChoiceField(
        queryset=Resume.objects.none(),
        required=False,
        empty_label='Do not attach a resume',
        label='Attach a resume (optional)',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    share_match = forms.BooleanField(
        required=False,
        initial=False,
        label='Share my skill match score for this role',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    class Meta:
        model = Application
        fields = (
            'applicant_name',
            'contact_email',
            'cover_note',
            'resume',
            'share_match',
        )
        widgets = {
            'applicant_name': forms.TextInput(attrs={
                'class': 'form-control',
                'maxlength': 120,
                'placeholder': 'Your full name',
            }),
            'contact_email': forms.EmailInput(attrs={
                'class': 'form-control',
                'placeholder': 'you@example.com',
            }),
            'cover_note': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 5,
                'maxlength': 1500,
                'placeholder': 'Explain why this role fits your skills and goals (at least 20 characters)…',
            }),
        }
        labels = {
            'applicant_name': 'Full name',
            'contact_email': 'Contact email',
            'cover_note': 'Cover note (minimum 20 characters)',
        }

    def __init__(self, *args, student=None, vacancy=None, **kwargs):
        self.student = student
        self.vacancy = vacancy
        self.latest_analysis = None
        super().__init__(*args, **kwargs)
        if student is not None:
            self.fields['resume'].queryset = Resume.objects.filter(student=student).order_by('-uploaded_at')
            if vacancy is not None and vacancy.job_role_id:
                self.latest_analysis = (
                    SkillAnalysis.objects
                    .filter(student=student, job_role_id=vacancy.job_role_id)
                    .order_by('-created_at', '-pk')
                    .first()
                )

    def clean_cover_note(self):
        note = (self.cleaned_data.get('cover_note') or '').strip()
        if len(note) < 20:
            raise ValidationError('Cover note must be at least 20 characters.')
        return note

    def clean_share_match(self):
        share = bool(self.cleaned_data.get('share_match'))
        if share and self.latest_analysis is None:
            raise ValidationError(
                'You do not have a skill match check for this vacancy role yet.'
            )
        return share
