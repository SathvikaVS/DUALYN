from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.urls import reverse

from accounts.models import UserRole
from skills.models import Skill
from jobs.models import JobRole, JobSkill
from analysis.models import SkillAnalysis, SkillGap
from recommendations.models import LearningRoadmap, RoadmapItem
from feedback.models import RecommendationRating


class RecommendationRatingTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.student_a = User.objects.create_user('student_a', 'student_a@example.com', 'pass12345')
        UserRole.objects.get_or_create(user=self.student_a, defaults={'role': UserRole.STUDENT, 'is_verified': True})

        self.student_b = User.objects.create_user('student_b', 'student_b@example.com', 'pass12345')
        UserRole.objects.get_or_create(user=self.student_b, defaults={'role': UserRole.STUDENT, 'is_verified': True})

        self.staff_user = User.objects.create_user('staff_user', 'staff@example.com', 'pass12345', is_staff=True)
        UserRole.objects.get_or_create(user=self.staff_user, defaults={'role': UserRole.STUDENT, 'is_verified': True})

        self.admin_user = User.objects.create_user('admin_user', 'admin@example.com', 'pass12345')
        UserRole.objects.get_or_create(user=self.admin_user, defaults={'role': UserRole.ADMIN, 'is_verified': True})

        self.company_user = User.objects.create_user('company_user', 'company@example.com', 'pass12345')
        UserRole.objects.get_or_create(user=self.company_user, defaults={'role': UserRole.COMPANY, 'is_verified': True})

        self.professor_user = User.objects.create_user('prof_user', 'prof@example.com', 'pass12345')
        UserRole.objects.get_or_create(user=self.professor_user, defaults={'role': UserRole.PROFESSOR, 'is_verified': True})

        self.python = Skill.objects.create(name='Python')
        self.django = Skill.objects.create(name='Django')
        self.docker = Skill.objects.create(name='Docker')

        self.job = JobRole.objects.create(title='Backend Developer')
        JobSkill.objects.create(job_role=self.job, skill=self.python, importance_weight=5)
        JobSkill.objects.create(job_role=self.job, skill=self.django, importance_weight=4)

        # Setup analysis and roadmap for student_a
        self.analysis_a = SkillAnalysis.objects.create(student=self.student_a, job_role=self.job, readiness_score=50)
        self.gap_python_a = SkillGap.objects.create(analysis=self.analysis_a, skill=self.python, status='missing', priority='high')
        self.gap_django_a = SkillGap.objects.create(analysis=self.analysis_a, skill=self.django, status='missing', priority='high')
        self.roadmap_a = LearningRoadmap.objects.create(analysis=self.analysis_a)
        self.item_python_a = RoadmapItem.objects.create(
            roadmap=self.roadmap_a,
            skill_gap=self.gap_python_a,
            phase=1,
            order=1,
            task_idea='Learn Python basics',
            learning_outcome='Understand Python syntax'
        )
        self.item_django_a = RoadmapItem.objects.create(
            roadmap=self.roadmap_a,
            skill_gap=self.gap_django_a,
            phase=2,
            order=1,
            task_idea='Build Django app',
            learning_outcome='Create views and models'
        )

        # Setup analysis and roadmap for student_b
        self.analysis_b = SkillAnalysis.objects.create(student=self.student_b, job_role=self.job, readiness_score=40)
        self.gap_python_b = SkillGap.objects.create(analysis=self.analysis_b, skill=self.python, status='missing', priority='high')
        self.roadmap_b = LearningRoadmap.objects.create(analysis=self.analysis_b)
        self.item_python_b = RoadmapItem.objects.create(
            roadmap=self.roadmap_b,
            skill_gap=self.gap_python_b,
            phase=1,
            order=1,
            task_idea='Python for student B',
            learning_outcome='Python comprehension'
        )

    def test_rate_roadmap_item_happy_path(self):
        """A student can rate their own roadmap item with helpful=True."""
        self.client.force_login(self.student_a)
        url = reverse('feedback:rate_recommendation', kwargs={'item_id': self.item_python_a.pk})
        response = self.client.post(url, {'helpful': 'true'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(RecommendationRating.objects.count(), 1)
        rating = RecommendationRating.objects.first()
        self.assertEqual(rating.student, self.student_a)
        self.assertEqual(rating.roadmap_item, self.item_python_a)
        self.assertTrue(rating.helpful)

    def test_rate_roadmap_item_rerate_updates_existing(self):
        """Rating again updates the rating rather than creating duplicate rows."""
        self.client.force_login(self.student_a)
        url = reverse('feedback:rate_recommendation', kwargs={'item_id': self.item_python_a.pk})

        # First rating: helpful
        self.client.post(url, {'helpful': 'true'})
        self.assertEqual(RecommendationRating.objects.count(), 1)
        self.assertTrue(RecommendationRating.objects.first().helpful)

        # Second rating: unhelpful (helpful=false)
        response = self.client.post(url, {'helpful': 'false'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(RecommendationRating.objects.count(), 1)
        self.assertFalse(RecommendationRating.objects.first().helpful)

    def test_student_data_isolation_cannot_rate_another_students_item(self):
        """A student trying to rate an item belonging to another student gets 404."""
        self.client.force_login(self.student_b)
        url = reverse('feedback:rate_recommendation', kwargs={'item_id': self.item_python_a.pk})
        response = self.client.post(url, {'helpful': 'true'})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(RecommendationRating.objects.count(), 0)

    def test_get_rate_roadmap_item_returns_405(self):
        """GET request to rating endpoint is disallowed and returns 405."""
        self.client.force_login(self.student_a)
        url = reverse('feedback:rate_recommendation', kwargs={'item_id': self.item_python_a.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 405)

    def test_rate_via_ajax_returns_json(self):
        """Posting with AJAX header returns JSON with status and item info."""
        self.client.force_login(self.student_a)
        url = reverse('feedback:rate_recommendation', kwargs={'item_id': self.item_python_a.pk})
        response = self.client.post(url, {'helpful': 'true'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data.get('status'), 'ok')
        self.assertEqual(data.get('item_id'), self.item_python_a.pk)
        self.assertTrue(data.get('helpful'))

    def test_triage_access_control(self):
        """
        Staff triage page at /triage/ and /feedback/triage/ requires staff or admin role.
        Returns 404 for anonymous, student, company, and professor.
        Returns 200 for staff and admin.
        """
        urls = [reverse('triage'), reverse('feedback:triage')]

        for url in urls:
            # Anonymous
            anon_client = Client()
            res = anon_client.get(url)
            self.assertEqual(res.status_code, 404, f"Anonymous user got {res.status_code} on {url}")

            # Student
            self.client.force_login(self.student_a)
            res = self.client.get(url)
            self.assertEqual(res.status_code, 404, f"Student got {res.status_code} on {url}")

            # Company
            self.client.force_login(self.company_user)
            res = self.client.get(url)
            self.assertEqual(res.status_code, 404, f"Company user got {res.status_code} on {url}")

            # Professor
            self.client.force_login(self.professor_user)
            res = self.client.get(url)
            self.assertEqual(res.status_code, 404, f"Professor user got {res.status_code} on {url}")

            # Staff
            self.client.force_login(self.staff_user)
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200, f"Staff user got {res.status_code} on {url}")

            # Admin role
            self.client.force_login(self.admin_user)
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200, f"Admin role got {res.status_code} on {url}")

    def test_triage_ordering_and_min_ratings_threshold(self):
        """
        Triage page:
        - Only shows skills with at least 3 ratings.
        - Sorts worst first (lowest helpful percentage first).
        """
        # Create users 3, 4, 5 for multiple ratings
        u3 = User.objects.create_user('user3', 'u3@example.com', 'pass123')
        u4 = User.objects.create_user('user4', 'u4@example.com', 'pass123')
        u5 = User.objects.create_user('user5', 'u5@example.com', 'pass123')

        # Python: 1 helpful, 3 unhelpful -> 4 ratings, 25.0% helpful
        RecommendationRating.objects.create(student=self.student_a, roadmap_item=self.item_python_a, helpful=False)
        RecommendationRating.objects.create(student=self.student_b, roadmap_item=self.item_python_a, helpful=False)
        RecommendationRating.objects.create(student=u3, roadmap_item=self.item_python_a, helpful=False)
        RecommendationRating.objects.create(student=u4, roadmap_item=self.item_python_a, helpful=True)

        # Django: 3 helpful, 0 unhelpful -> 3 ratings, 100.0% helpful
        RecommendationRating.objects.create(student=self.student_a, roadmap_item=self.item_django_a, helpful=True)
        RecommendationRating.objects.create(student=u3, roadmap_item=self.item_django_a, helpful=True)
        RecommendationRating.objects.create(student=u4, roadmap_item=self.item_django_a, helpful=True)

        # Docker item: 2 ratings (< 3 threshold) -> should be excluded!
        gap_docker = SkillGap.objects.create(analysis=self.analysis_a, skill=self.docker, status='missing', priority='medium')
        item_docker = RoadmapItem.objects.create(
            roadmap=self.roadmap_a,
            skill_gap=gap_docker,
            phase=3,
            order=1,
            task_idea='Containerize app'
        )
        RecommendationRating.objects.create(student=self.student_a, roadmap_item=item_docker, helpful=False)
        RecommendationRating.objects.create(student=u3, roadmap_item=item_docker, helpful=False)

        self.client.force_login(self.staff_user)
        response = self.client.get(reverse('feedback:triage'))
        self.assertEqual(response.status_code, 200)

        skills = response.context['skills']
        # Only Python and Django should appear (Docker has only 2 ratings)
        skill_names = [s['skill'].name for s in skills]
        self.assertIn('Python', skill_names)
        self.assertIn('Django', skill_names)
        self.assertNotIn('Docker', skill_names)

        # Python (25%) must appear before Django (100%)
        self.assertEqual(skill_names[0], 'Python')
        self.assertEqual(skill_names[1], 'Django')
        self.assertEqual(skills[0]['helpful_percentage'], 25.0)
        self.assertEqual(skills[1]['helpful_percentage'], 100.0)

    def test_report_page_shows_active_rating(self):
        """Report view highlights the user's existing thumbs up or down selection."""
        RecommendationRating.objects.create(student=self.student_a, roadmap_item=self.item_python_a, helpful=True)
        self.client.force_login(self.student_a)
        response = self.client.get(reverse('analysis:report', kwargs={'pk': self.analysis_a.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertIn('helpful_item_ids', response.context)
        self.assertIn(self.item_python_a.pk, response.context['helpful_item_ids'])
        self.assertNotIn(self.item_python_a.pk, response.context['unhelpful_item_ids'])
