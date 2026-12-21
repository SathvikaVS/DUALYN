from django.contrib.auth.models import User
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import UserRole
from analysis.models import SkillAnalysis, SkillGap
from jobs.models import JobRole
from resumes.models import Resume
from skills.models import Skill
from students.models import Student_Profile
from .models import Cohort, CohortMembership


class CohortTests(TestCase):
    def setUp(self):
        self.client = Client()

        self.prof_a = User.objects.create_user('prof_a', 'profa@example.com', 'pass12345')
        UserRole.objects.create(user=self.prof_a, role=UserRole.PROFESSOR, organization='State Univ')

        self.prof_b = User.objects.create_user('prof_b', 'profb@example.com', 'pass12345')
        UserRole.objects.create(user=self.prof_b, role=UserRole.PROFESSOR, organization='Tech Inst')

        self.company = User.objects.create_user('company_u', 'comp@example.com', 'pass12345')
        UserRole.objects.create(user=self.company, role=UserRole.COMPANY, is_verified=True)

        self.student_role_user = User.objects.create_user('student_main', 'smain@example.com', 'pass12345')
        UserRole.objects.create(user=self.student_role_user, role=UserRole.STUDENT)

        self.cohort_a = Cohort.objects.create(professor=self.prof_a, name='CS 401 Fall')

        self.python, _ = Skill.objects.get_or_create(name='Python')
        self.docker, _ = Skill.objects.get_or_create(name='Docker')
        self.sql, _ = Skill.objects.get_or_create(name='SQL')

        self.backend_role, _ = JobRole.objects.get_or_create(title='Backend Developer')
        self.data_role, _ = JobRole.objects.get_or_create(title='Data Engineer')

    def _create_student(self, idx, full_name=None):
        username = f'cohort_student_{idx}'
        email = f'secret_email_{idx}@example.com'
        user = User.objects.create_user(username, email, 'pass12345')
        UserRole.objects.create(user=user, role=UserRole.STUDENT)
        if full_name:
            Student_Profile.objects.update_or_create(
                User=user,
                defaults={'Full_name': full_name, 'College': 'Test Univ'},
            )
        return user

    def _create_analysis(self, student, job_role, score, missing_skills):
        analysis = SkillAnalysis.objects.create(
            student=student,
            job_role=job_role,
            readiness_score=score,
        )
        for skill in missing_skills:
            SkillGap.objects.create(
                analysis=analysis,
                skill=skill,
                status='missing',
                priority='high',
            )
        return analysis

    def test_cohort_join_code_and_private_default_model(self):
        c1 = Cohort.objects.create(professor=self.prof_a, name='Algorithms')
        c2 = Cohort.objects.create(professor=self.prof_a, name='Systems')
        self.assertTrue(c1.join_code)
        self.assertTrue(c2.join_code)
        self.assertNotEqual(c1.join_code, c2.join_code)

        membership = CohortMembership.objects.create(cohort=c1, student=self.student_role_user)
        self.assertFalse(membership.share_details)

        with self.assertRaises(IntegrityError):
            CohortMembership.objects.create(cohort=c1, student=self.student_role_user)

    def test_student_join_toggle_and_leave_flow(self):
        self.client.force_login(self.student_role_user)

        # Invalid code fails cleanly
        res = self.client.post(reverse('cohorts:join'), {'join_code': 'INVALID99'}, follow=True)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(CohortMembership.objects.filter(student=self.student_role_user).exists())

        # Valid code (case-insensitive with whitespace) joins privately by default
        res = self.client.post(
            reverse('cohorts:join'),
            {'join_code': f'  {self.cohort_a.join_code.lower()}  '},
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        membership = CohortMembership.objects.get(cohort=self.cohort_a, student=self.student_role_user)
        self.assertFalse(membership.share_details)
        self.assertContains(res, self.cohort_a.name)

        # Duplicate join does not fail or create extra row
        res = self.client.post(reverse('cohorts:join'), {'join_code': self.cohort_a.join_code})
        self.assertEqual(res.status_code, 302)
        self.assertEqual(CohortMembership.objects.filter(cohort=self.cohort_a, student=self.student_role_user).count(), 1)

        # Toggle share_details on and back off
        res = self.client.post(reverse('cohorts:toggle_share', kwargs={'pk': membership.pk}))
        self.assertEqual(res.status_code, 302)
        membership.refresh_from_db()
        self.assertTrue(membership.share_details)

        res = self.client.post(reverse('cohorts:toggle_share', kwargs={'pk': membership.pk}))
        self.assertEqual(res.status_code, 302)
        membership.refresh_from_db()
        self.assertFalse(membership.share_details)

        # Leave cohort removes membership
        res = self.client.post(reverse('cohorts:leave', kwargs={'pk': membership.pk}))
        self.assertEqual(res.status_code, 302)
        self.assertFalse(CohortMembership.objects.filter(pk=membership.pk).exists())

    def test_cross_student_isolation_and_post_only_guards(self):
        other_student = self._create_student(99)
        membership = CohortMembership.objects.create(cohort=self.cohort_a, student=other_student)

        self.client.force_login(self.student_role_user)
        self.assertEqual(
            self.client.post(reverse('cohorts:leave', kwargs={'pk': membership.pk})).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(reverse('cohorts:toggle_share', kwargs={'pk': membership.pk})).status_code,
            404,
        )
        self.assertTrue(CohortMembership.objects.filter(pk=membership.pk).exists())

        # State-changing routes reject GET with 405
        self.assertEqual(self.client.get(reverse('cohorts:join')).status_code, 405)
        self.assertEqual(
            self.client.get(reverse('cohorts:leave', kwargs={'pk': membership.pk})).status_code,
            405,
        )
        self.assertEqual(
            self.client.get(reverse('cohorts:toggle_share', kwargs={'pk': membership.pk})).status_code,
            405,
        )

    def test_five_student_threshold_and_latest_analysis_used(self):
        students = [self._create_student(i, full_name=f'Student {i}') for i in range(1, 7)]
        for s in students:
            CohortMembership.objects.create(cohort=self.cohort_a, student=s)

        # Student 1 has 5 historical analyses, but only counts as 1 student
        for old_score in (10.0, 20.0, 30.0, 40.0):
            self._create_analysis(students[0], self.data_role, old_score, [self.sql])
        # Student 1's LATEST analysis overrides the old ones
        self._create_analysis(students[0], self.backend_role, 80.0, [self.docker])

        # Students 2, 3, 4 get 1 analysis each (total 4 students with analyses; students 5 & 6 have none)
        self._create_analysis(students[1], self.backend_role, 60.0, [self.docker])
        self._create_analysis(students[2], self.backend_role, 70.0, [self.docker, self.python])
        self._create_analysis(students[3], self.data_role, 50.0, [self.sql])

        self.client.force_login(self.prof_a)
        dashboard_url = reverse('cohorts:professor_dashboard', kwargs={'pk': self.cohort_a.pk})

        # Fewer than 5 members have an analysis -> aggregates hidden, threshold notice shown
        res = self.client.get(dashboard_url)
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertIn('needs at least 5 students', html.lower())
        self.assertNotIn('Most common missing skills', html)
        self.assertNotIn('Average readiness per target role', html)

        # 5th student completes an analysis -> aggregates unlock and use each student's LATEST analysis
        self._create_analysis(students[4], self.data_role, 90.0, [self.docker])

        res = self.client.get(dashboard_url)
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertNotIn('needs at least 5 students', html.lower())
        self.assertIn('Most common missing skills', html)
        self.assertIn('Average readiness per target role', html)

        # Check aggregate context values:
        # Docker is missing in latest analyses of students 1, 2, 3, 5 (4 students)
        # Backend Developer latest scores: 80.0, 60.0, 70.0 -> avg 70.0
        # Data Engineer latest scores: 50.0, 90.0 -> avg 70.0 (old Student 1 Data Engineer scores excluded)
        missing_map = {item['skill_name']: item['missing_count'] for item in res.context['missing_skills']}
        self.assertEqual(missing_map.get('Docker'), 4)
        self.assertEqual(missing_map.get('SQL'), 1)

        role_map = {item['role_title']: item for item in res.context['role_readiness']}
        self.assertEqual(role_map['Backend Developer']['student_count'], 3)
        self.assertEqual(role_map['Backend Developer']['avg_readiness'], 70.0)
        self.assertEqual(role_map['Data Engineer']['student_count'], 2)
        self.assertEqual(role_map['Data Engineer']['avg_readiness'], 70.0)

    def test_share_details_respected_and_sensitive_data_never_exposed(self):
        private_student = self._create_student(10, full_name='Private Patty')
        shared_student = self._create_student(11, full_name='Shared Sam')

        Resume.objects.create(
            student=private_student,
            extracted_text='PRIVATE_RESUME_SECRET_TEXT_10',
        )
        Resume.objects.create(
            student=shared_student,
            extracted_text='SHARED_RESUME_SECRET_TEXT_11',
        )

        a_priv = self._create_analysis(private_student, self.backend_role, 55.0, [self.docker])
        a_shared = self._create_analysis(shared_student, self.data_role, 88.5, [self.sql])

        CohortMembership.objects.create(cohort=self.cohort_a, student=private_student, share_details=False)
        CohortMembership.objects.create(cohort=self.cohort_a, student=shared_student, share_details=True)

        self.client.force_login(self.prof_a)
        res = self.client.get(reverse('cohorts:professor_dashboard', kwargs={'pk': self.cohort_a.pk}))
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')

        # Opted-in student summary (name, role, score) is shown
        self.assertIn('Shared Sam', html)
        self.assertIn('Data Engineer', html)
        self.assertIn('88.5%', html)

        # Private student name/username is never shown
        self.assertNotIn('Private Patty', html)
        self.assertNotIn(private_student.username, html)

        # Emails, resume text, and full report URLs are NEVER shown
        self.assertNotIn(private_student.email, html)
        self.assertNotIn(shared_student.email, html)
        self.assertNotIn('PRIVATE_RESUME_SECRET_TEXT_10', html)
        self.assertNotIn('SHARED_RESUME_SECRET_TEXT_11', html)
        self.assertNotIn(reverse('analysis:report', kwargs={'pk': a_priv.pk}), html)
        self.assertNotIn(reverse('analysis:report', kwargs={'pk': a_shared.pk}), html)

    def test_cross_professor_isolation_and_professor_cohort_creation(self):
        # Prof A creates a cohort via POST
        prof_a_client = Client()
        prof_a_client.force_login(self.prof_a)
        res = prof_a_client.post(reverse('cohorts:create'), {'name': 'ML Capstone'}, follow=True)
        self.assertEqual(res.status_code, 200)
        new_cohort = Cohort.objects.get(name='ML Capstone')
        self.assertEqual(new_cohort.professor, self.prof_a)

        # Prof B sees only their own cohorts and gets 404 on Prof A's cohort dashboard
        prof_b_client = Client()
        prof_b_client.force_login(self.prof_b)
        list_res = prof_b_client.get(reverse('cohorts:professor_cohorts'))
        self.assertEqual(list_res.status_code, 200)
        self.assertNotContains(list_res, self.cohort_a.name)
        self.assertNotContains(list_res, new_cohort.name)

        dash_res = prof_b_client.get(reverse('cohorts:professor_dashboard', kwargs={'pk': self.cohort_a.pk}))
        self.assertEqual(dash_res.status_code, 404)

    def test_student_company_and_anonymous_access_denied_to_professor_pages(self):
        prof_urls = [
            reverse('cohorts:professor_cohorts'),
            reverse('cohorts:professor_dashboard', kwargs={'pk': self.cohort_a.pk}),
        ]

        # Anonymous redirected to login (302)
        self.client.logout()
        for url in prof_urls:
            self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(
            self.client.post(reverse('cohorts:create'), {'name': 'Hack Cohort'}).status_code,
            302,
        )
        self.assertEqual(self.client.get(reverse('cohorts:student_cohorts')).status_code, 302)

        # Student denied (403)
        self.client.force_login(self.student_role_user)
        for url in prof_urls:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(
            self.client.post(reverse('cohorts:create'), {'name': 'Hack Cohort'}).status_code,
            403,
        )

        # Company denied (403)
        self.client.force_login(self.company)
        for url in prof_urls:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(
            self.client.post(reverse('cohorts:create'), {'name': 'Hack Cohort'}).status_code,
            403,
        )
        self.assertFalse(Cohort.objects.filter(name='Hack Cohort').exists())
