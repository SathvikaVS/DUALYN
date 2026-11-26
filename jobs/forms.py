from django import forms
from skills.models import Skill
from .models import JobRole, JobSkill


class JobRoleForm(forms.ModelForm):
    class Meta:
        model = JobRole
        fields = ['title', 'description', 'is_published']
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Senior Backend Engineer',
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Describe role responsibilities, tech stack, and qualifications...',
            }),
            'is_published': forms.CheckboxInput(attrs={
                'class': 'form-check-input',
            }),
        }


class JobSkillForm(forms.ModelForm):
    LEVEL_CHOICES = [
        ('Beginner', 'Beginner'),
        ('Intermediate', 'Intermediate'),
        ('Advanced', 'Advanced'),
    ]

    required_level = forms.ChoiceField(
        choices=LEVEL_CHOICES,
        initial='Intermediate',
        widget=forms.Select(attrs={'class': 'form-select'})
    )

    class Meta:
        model = JobSkill
        fields = ['skill', 'importance_weight', 'required_level']
        widgets = {
            'skill': forms.Select(attrs={'class': 'form-select'}),
            'importance_weight': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['skill'].queryset = Skill.objects.all().order_by('name')
