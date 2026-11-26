from django import forms
from .models import Cohort


class CohortForm(forms.ModelForm):
    class Meta:
        model = Cohort
        fields = ['name']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., CS 401 Software Engineering',
                'maxlength': '150',
            }),
        }


class JoinCohortForm(forms.Form):
    join_code = forms.CharField(
        max_length=16,
        strip=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control text-uppercase',
            'placeholder': 'Enter cohort code (e.g., AB12CD34)',
        }),
    )
