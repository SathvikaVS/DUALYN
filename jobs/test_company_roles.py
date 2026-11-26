import tempfile
from django.test import TestCase, Client, override_settings
from django.contrib.auth.models import User
from django.urls import reverse

from accounts.models import UserRole
from skills.models import Skill, StudentSkill
from jobs.models import JobRole, JobSkill
from analysis.models import SkillAnalysis
from analysis.services.gap_engine import evaluate_role_readiness
from analysis.services.best_fit import rank_roles_for, rank_company_roles_for


@override_settings(MEDIA_ROOT=tempfile.gettempdir())
class CompanyJobRolesTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Skills
        self.python, _ = Skill.objects.get_or_create(name='Python')
        self.django_skill, _ = Skill.objects.get_or_create(name='Django')
        self.docker, _ = Skill.objects.get_or_create(name='Docker')
        self.react, _ = Skill.objects.get_or_create(name='React')

        # Existing seeded canonical role (owner=None, is_published=True)
        self.canonical_role, _ = JobRole.objects.get_or_create(
            title='Seeded Python Developer',
            defaults={'description': 'Canonical system benchmark role', 'is_published': True}
        )
        JobSkill.objects.get_or_create(
            job_role=self.canonical_role,
            skill=self.python,
            defaults={'importance_weight': 5, 'is_fundamental': True}
        )

        # Student user
        self.student = User.objects.create_user('student_sam', 'sam@example.com', 'pass123')
        UserRole.objects.get_or_create(user=self.student, defaults={'role': UserRole.STUDENT})
        StudentSkill.objects.create(student=self.student, skill=self.python, level='advanced')
        StudentSkill.objects.create(student=self.student, skill=self.django_skill, level='intermediate')

        # Professor user
        self.professor = User.objects.create_user('prof_oak', 'oak@example.com', 'pass123')
        UserRole.objects.get_or_create(user=self.professor, defaults={'role': UserRole.PROFESSOR, 'is_verified': True})

        # Unverified company
        self.unverified_company = User.objects.create_user('startup_unverified', 'unverified@example.com', 'pass123')
        UserRole.objects.get_or_create(
            user=self.unverified_company,
            defaults={'role': UserRole.COMPANY, 'organization': 'Early Stage LLC', 'is_verified': False}
        )

        # Verified Company A
        self.company_a = User.objects.create_user('company_a', 'a@example.com', 'pass123')
        UserRole.objects.get_or_create(
            user=self.company_a,
            defaults={'role': UserRole.COMPANY, 'organization': 'Acme Corp', 'is_verified': True}
        )

        # Verified Company B
        self.company_b = User.objects.create_user('company_b', 'b@example.com', 'pass123')
        UserRole.objects.get_or_create(
            user=self.company_b,
            defaults={'role': UserRole.COMPANY, 'organization': 'Beta Inc', 'is_verified': True}
        )

        # Admin user
        self.admin = User.objects.create_superuser('admin_chief', 'admin@example.com', 'pass123')
        UserRole.objects.get_or_create(
            user=self.admin,
            defaults={'role': UserRole.ADMIN, 'is_verified': True}
        )

        # Company A's role
        self.role_a = JobRole.objects.create(
            title='Backend Engineer at Acme',
            description='Build microservices using Python and Django',
            owner=self.company_a,
            is_published=True
        )
        self.job_skill_python_a = JobSkill.objects.create(
            job_role=self.role_a,
            skill=self.python,
            importance_weight=5,
            required_level='Advanced',
            is_fundamental=True
        )
        self.job_skill_django_a = JobSkill.objects.create(
            job_role=self.role_a,
            skill=self.django_skill,
            importance_weight=4,
            required_level='Intermediate'
        )

        # Company B's role
        self.role_b = JobRole.objects.create(
            title='Frontend Lead at Beta',
            description='Build interactive interfaces with React',
            owner=self.company_b,
            is_published=True
        )
        self.job_skill_react_b = JobSkill.objects.create(
            job_role=self.role_b,
            skill=self.react,
            importance_weight=5,
            required_level='Advanced'
        )

    # ---------------------------------------------------------
    # Permissions Matrix
    # ---------------------------------------------------------

    def test_student_cannot_manage_or_create_roles(self):
        """Students cannot access role management or create/unpublish roles (403)."""
        self.client.force_login(self.student)

        # Manage view forbidden
        res = self.client.get(reverse('jobs:manage_roles'))
        self.assertEqual(res.status_code, 403)

        # Create view forbidden
        res = self.client.get(reverse('jobs:create_role'))
        self.assertEqual(res.status_code, 403)
        res = self.client.post(reverse('jobs:create_role'), {'title': 'Hacker Role'})
        self.assertEqual(res.status_code, 403)

        # Unpublish forbidden
        res = self.client.post(reverse('jobs:unpublish_role', kwargs={'pk': self.role_a.pk}))
        self.assertEqual(res.status_code, 403)

        # Student CAN view company roles page (200)
        res = self.client.get(reverse('jobs:company_roles'))
        self.assertEqual(res.status_code, 200)

    def test_professor_cannot_manage_or_create_roles(self):
        """Professors cannot create, edit, or unpublish company roles (403)."""
        self.client.force_login(self.professor)

        res = self.client.get(reverse('jobs:manage_roles'))
        self.assertEqual(res.status_code, 403)

        res = self.client.post(reverse('jobs:create_role'), {'title': 'Research Scientist'})
        self.assertEqual(res.status_code, 403)

        res = self.client.post(reverse('jobs:unpublish_role', kwargs={'pk': self.role_a.pk}))
        self.assertEqual(res.status_code, 403)

    def test_unverified_company_sees_pending_message_and_cannot_publish(self):
        """Unverified companies see a pending verification notice and cannot publish or create roles."""
        self.client.force_login(self.unverified_company)

        # Can view manage page, but sees pending verification message
        res = self.client.get(reverse('jobs:manage_roles'))
        self.assertEqual(res.status_code, 200)
        self.assertIn("pending verification", res.content.decode('utf-8').lower())
        self.assertFalse(res.context['is_verified'])

        # Attempt to create/publish role is rejected with 403
        res = self.client.post(reverse('jobs:create_role'), {
            'title': 'Unverified Role',
            'description': 'Should not be allowed',
            'is_published': True,
        })
        self.assertEqual(res.status_code, 403)
        self.assertFalse(JobRole.objects.filter(title='Unverified Role').exists())

        # Attempt to publish a role is rejected with 403
        unverified_role = JobRole.objects.create(
            title='Draft Role',
            owner=self.unverified_company,
            is_published=False
        )
        res = self.client.post(reverse('jobs:publish_role', kwargs={'pk': unverified_role.pk}))
        self.assertEqual(res.status_code, 403)
        unverified_role.refresh_from_db()
        self.assertFalse(unverified_role.is_published)

    def test_verified_company_can_create_edit_and_unpublish_own_role(self):
        """Verified companies can create, edit, and unpublish their own roles."""
        self.client.force_login(self.company_a)

        # 1. Create a new role with an initial skill
        res = self.client.post(reverse('jobs:create_role'), {
            'title': 'Cloud Architect at Acme',
            'description': 'AWS and Docker infrastructure',
            'is_published': 'on',
            'skill': self.docker.pk,
            'importance_weight': 4,
            'required_level': 'Advanced',
        })
        self.assertEqual(res.status_code, 302)
        new_role = JobRole.objects.get(title='Cloud Architect at Acme')
        self.assertEqual(new_role.owner, self.company_a)
        self.assertTrue(new_role.is_published)
        self.assertEqual(new_role.job_skills.count(), 1)
        self.assertEqual(new_role.job_skills.first().skill, self.docker)

        # 2. Edit the role
        edit_url = reverse('jobs:edit_role', kwargs={'pk': new_role.pk})
        res = self.client.post(edit_url, {
            'action': 'update_role',
            'title': 'Senior Cloud Architect at Acme',
            'description': 'Updated cloud description',
            'is_published': 'on',
        })
        self.assertEqual(res.status_code, 302)
        new_role.refresh_from_db()
        self.assertEqual(new_role.title, 'Senior Cloud Architect at Acme')

        # 3. Add another required skill
        res = self.client.post(edit_url, {
            'action': 'add_skill',
            'skill': self.python.pk,
            'importance_weight': 5,
            'required_level': 'Advanced',
        })
        self.assertEqual(res.status_code, 302)
        self.assertEqual(new_role.job_skills.count(), 2)

        # 4. Remove a skill
        skill_to_remove = new_role.job_skills.get(skill=self.docker)
        res = self.client.post(reverse('jobs:remove_job_skill', kwargs={'pk': new_role.pk, 'skill_pk': skill_to_remove.pk}))
        self.assertEqual(res.status_code, 302)
        self.assertEqual(new_role.job_skills.count(), 1)

        # 5. Unpublish own role
        res = self.client.post(reverse('jobs:unpublish_role', kwargs={'pk': new_role.pk}))
        self.assertEqual(res.status_code, 302)
        new_role.refresh_from_db()
        self.assertFalse(new_role.is_published)

        # 6. Re-publish own role
        res = self.client.post(reverse('jobs:publish_role', kwargs={'pk': new_role.pk}))
        self.assertEqual(res.status_code, 302)
        new_role.refresh_from_db()
        self.assertTrue(new_role.is_published)

    def test_company_cannot_edit_or_unpublish_another_companys_role(self):
        """A company attempting to edit or unpublish another company's role gets 404 (isolation)."""
        self.client.force_login(self.company_b)

        # Company B tries to view/edit Company A's role
        res = self.client.get(reverse('jobs:edit_role', kwargs={'pk': self.role_a.pk}))
        self.assertEqual(res.status_code, 404)

        res = self.client.post(reverse('jobs:edit_role', kwargs={'pk': self.role_a.pk}), {
            'title': 'Hacked Role Title',
            'is_published': 'on',
        })
        self.assertEqual(res.status_code, 404)

        # Company B tries to unpublish Company A's role
        res = self.client.post(reverse('jobs:unpublish_role', kwargs={'pk': self.role_a.pk}))
        self.assertEqual(res.status_code, 404)

        # Company B tries to remove skill from Company A's role
        res = self.client.post(reverse('jobs:remove_job_skill', kwargs={
            'pk': self.role_a.pk,
            'skill_pk': self.job_skill_python_a.pk
        }))
        self.assertEqual(res.status_code, 404)

        # Company B tries to edit seeded canonical role (owner=None)
        res = self.client.get(reverse('jobs:edit_role', kwargs={'pk': self.canonical_role.pk}))
        self.assertEqual(res.status_code, 404)

    def test_admin_manages_everything(self):
        """Admin can access manage page, edit any role, and unpublish any role."""
        self.client.force_login(self.admin)

        # Admin views manage page
        res = self.client.get(reverse('jobs:manage_roles'))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.context['is_admin'])

        # Admin can edit Company A's role
        res = self.client.get(reverse('jobs:edit_role', kwargs={'pk': self.role_a.pk}))
        self.assertEqual(res.status_code, 200)

        res = self.client.post(reverse('jobs:edit_role', kwargs={'pk': self.role_a.pk}), {
            'action': 'update_role',
            'title': 'Acme Backend Engineer (Admin Modified)',
            'description': 'Updated by administrator',
            'is_published': 'on',
        })
        self.assertEqual(res.status_code, 302)
        self.role_a.refresh_from_db()
        self.assertEqual(self.role_a.title, 'Acme Backend Engineer (Admin Modified)')

        # Admin can unpublish Company A's role
        res = self.client.post(reverse('jobs:unpublish_role', kwargs={'pk': self.role_a.pk}))
        self.assertEqual(res.status_code, 302)
        self.role_a.refresh_from_db()
        self.assertFalse(self.role_a.is_published)

    # ---------------------------------------------------------
    # Published vs Unpublished Visibility
    # ---------------------------------------------------------

    def test_unpublished_roles_are_hidden_from_students(self):
        """Unpublished company roles are hidden from the student company roles page."""
        self.client.force_login(self.student)

        # When published: Role A is visible
        res = self.client.get(reverse('jobs:company_roles'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Backend Engineer at Acme')

        # Unpublish Role A
        self.role_a.is_published = False
        self.role_a.save()

        # When unpublished: Role A is hidden
        res = self.client.get(reverse('jobs:company_roles'))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, 'Backend Engineer at Acme')

        # Also verified at service level
        ranked = rank_company_roles_for(self.student)
        role_ids = [item['role'].id for item in ranked]
        self.assertNotIn(self.role_a.id, role_ids)

    # ---------------------------------------------------------
    # Match percentage equals best-fit for the same role
    # ---------------------------------------------------------

    def test_match_percentage_equals_best_fit_for_same_role(self):
        """Match percentage on company roles page exactly equals best-fit score for the same role."""
        # Calculate expected score via best_fit service
        best_fit_results = rank_roles_for(self.student, roles=[self.role_a])
        self.assertEqual(len(best_fit_results), 1)
        expected_score = best_fit_results[0]['score']

        # Query via company matching service
        company_results = rank_company_roles_for(self.student)
        matching_item = next(item for item in company_results if item['role'].id == self.role_a.id)
        self.assertEqual(matching_item['score'], expected_score)

        # Also equals evaluate_role_readiness directly
        eval_result = evaluate_role_readiness(self.student, self.role_a)
        self.assertEqual(matching_item['score'], eval_result['readiness_score'])

        # Check view output
        initial_analyses = SkillAnalysis.objects.count()
        self.client.force_login(self.student)
        res = self.client.get(reverse('jobs:company_roles'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, f"{int(round(expected_score))}% match")

        # Crucial check: verify nothing was persisted to database
        self.assertEqual(SkillAnalysis.objects.count(), initial_analyses)

    # ---------------------------------------------------------
    # Existing seeded roles unaffected
    # ---------------------------------------------------------

    def test_existing_seeded_roles_are_unaffected(self):
        """Canonical seeded roles (owner=None) remain published and work in standard views."""
        self.canonical_role.refresh_from_db()
        self.assertIsNone(self.canonical_role.owner)
        self.assertTrue(self.canonical_role.is_published)

        # Seeded roles appear in Best-fit roles
        best_fit_roles = rank_roles_for(self.student)
        seeded_ids = [item['role'].id for item in best_fit_roles]
        self.assertIn(self.canonical_role.id, seeded_ids)

        # Seeded roles DO NOT appear on the Company roles page (only company-owned roles appear)
        self.client.force_login(self.student)
        res = self.client.get(reverse('jobs:company_roles'))
        self.assertNotContains(res, 'Seeded Python Developer')

        company_roles = rank_company_roles_for(self.student)
        company_ids = [item['role'].id for item in company_roles]
        self.assertNotIn(self.canonical_role.id, company_ids)

    # ---------------------------------------------------------
    # Student data isolation: companies never see student data
    # ---------------------------------------------------------

    def test_companies_never_see_student_data(self):
        """Company management views never leak any student profiles, resumes, or analyses."""
        self.client.force_login(self.company_a)

        res = self.client.get(reverse('jobs:manage_roles'))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, 'student_sam')
        self.assertNotContains(res, 'sam@example.com')

        res = self.client.get(reverse('jobs:edit_role', kwargs={'pk': self.role_a.pk}))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, 'student_sam')
