import datetime
import importlib
import os
import tempfile
from unittest.mock import patch

from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection
from django.test import Client, RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import clear_url_caches, reverse
from django.utils import timezone

import config.urls
from accounts.models import UserRole
from analysis.models import SkillAnalysis
from collaborators.models import CollaboratorProfile
from collaborators.services import approve_profile, reject_profile
from jobs.models import JobRole
from resumes.models import Resume
from vacancies.models import Vacancy
from .admin import ApplicationAdmin
from .models import Application


class ApplicationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.factory = RequestFactory()
        self.temp_dir = tempfile.mkdtemp()

        self.role_backend, _ = JobRole.objects.get_or_create(title='Backend Intern Role')
        self.role_other, _ = JobRole.objects.get_or_create(title='Frontend Role')

        # Approved employer A
        self.employer_a = User.objects.create_user('app_emp_a', 'empa@private.example.com', 'pass12345')
        self.profile_a = CollaboratorProfile.objects.create(
            user=self.employer_a,
            collaborator_type=CollaboratorProfile.TYPE_COMPANY,
            organization='Alpha Tech',
            display_name='Alpha Hiring',
            headline='Building APIs',
            is_public=True,
        )
        approve_profile(self.profile_a)

        # Approved employer B
        self.employer_b = User.objects.create_user('app_emp_b', 'empb@private.example.com', 'pass12345')
        self.profile_b = CollaboratorProfile.objects.create(
            user=self.employer_b,
            collaborator_type=CollaboratorProfile.TYPE_COMPANY,
            organization='Beta Corp',
            display_name='Beta Hiring',
            headline='Building Systems',
            is_public=True,
        )
        approve_profile(self.profile_b)

        # Pending collaborator
        self.pending_user = User.objects.create_user('app_pending', 'pend@private.example.com', 'pass12345')
        CollaboratorProfile.objects.create(
            user=self.pending_user,
            collaborator_type=CollaboratorProfile.TYPE_COMPANY,
            organization='Pending Co',
            display_name='Pending Co',
            headline='Pending',
        )

        # Students
        self.student = User.objects.create_user('app_student', 'stud@private.example.com', 'pass12345')
        UserRole.objects.create(user=self.student, role=UserRole.STUDENT)

        self.other_student = User.objects.create_user('app_other_stud', 'ostud@private.example.com', 'pass12345')
        UserRole.objects.create(user=self.other_student, role=UserRole.STUDENT)

        self.admin_user = User.objects.create_superuser('app_admin', 'aadmin@private.example.com', 'pass12345')
        UserRole.objects.create(user=self.admin_user, role=UserRole.ADMIN, is_verified=True)

        self.vacancy = Vacancy.objects.create(
            collaborator=self.profile_a,
            title='Backend Engineering Internship',
            job_role=self.role_backend,
            employment_type=Vacancy.EMPLOYMENT_INTERNSHIP,
            work_mode=Vacancy.MODE_REMOTE,
            experience_level=Vacancy.LEVEL_FRESHER,
            description='Work on APIs',
            accepts_applications=True,
            status=Vacancy.STATUS_OPEN,
        )

        self.vacancy_ext_only = Vacancy.objects.create(
            collaborator=self.profile_a,
            title='External Only Role',
            job_role=self.role_backend,
            employment_type=Vacancy.EMPLOYMENT_FULL_TIME,
            work_mode=Vacancy.MODE_ONSITE,
            experience_level=Vacancy.LEVEL_JUNIOR,
            description='Apply externally only',
            accepts_applications=False,
            apply_url='https://example.com/external',
            status=Vacancy.STATUS_OPEN,
        )

    def _create_resume(self, student, filename='cv.pdf', content=b'%PDF-1.4 resume bytes'):
        with override_settings(MEDIA_ROOT=self.temp_dir):
            f = SimpleUploadedFile(filename, content, content_type='application/pdf')
            return Resume.objects.create(student=student, file=f, extracted_text='Python Django')

    def test_apply_form_validation_and_match_sharing_snapshots(self):
        apply_url = reverse('applications:apply', kwargs={'slug': self.vacancy.slug})
        self.assertEqual(self.client.get(apply_url).status_code, 302)

        with override_settings(MEDIA_ROOT=self.temp_dir):
            own_resume = self._create_resume(self.student, 'my_cv.pdf')
            other_resume = self._create_resume(self.other_student, 'other_cv.pdf')

            self.client.force_login(self.student)

            # Side panel lists privacy rules
            res_get = self.client.get(apply_url)
            self.assertEqual(res_get.status_code, 200)
            self.assertContains(res_get, 'What Alpha Tech will see')

            # Cover note < 20 chars rejected
            res_short = self.client.post(apply_url, {
                'applicant_name': 'Alice Student',
                'contact_email': 'alice@example.com',
                'cover_note': 'Too short note.',
            })
            self.assertEqual(res_short.status_code, 200)
            self.assertFalse(Application.objects.exists())

            # Cannot attach another student's resume
            res_other_res = self.client.post(apply_url, {
                'applicant_name': 'Alice Student',
                'contact_email': 'alice@example.com',
                'cover_note': 'This cover note is definitely longer than twenty characters.',
                'resume': other_resume.pk,
            })
            self.assertEqual(res_other_res.status_code, 200)
            self.assertFalse(Application.objects.exists())

            # Cannot tick share_match without a SkillAnalysis for vacancy.job_role
            SkillAnalysis.objects.create(student=self.student, job_role=self.role_other, readiness_score=95.0)
            res_no_match = self.client.post(apply_url, {
                'applicant_name': 'Alice Student',
                'contact_email': 'alice@example.com',
                'cover_note': 'This cover note is definitely longer than twenty characters.',
                'share_match': True,
            })
            self.assertEqual(res_no_match.status_code, 200)
            self.assertFalse(Application.objects.exists())

            # Even if student HAS an analysis, leaving share_match unchecked stores NO match score
            SkillAnalysis.objects.create(student=self.student, job_role=self.role_backend, readiness_score=44.0)
            newest_analysis = SkillAnalysis.objects.create(
                student=self.student,
                job_role=self.role_backend,
                readiness_score=87.5,
            )

            # Submit with share_match omitted + forged status/match_score
            res_ok = self.client.post(apply_url, {
                'applicant_name': 'Alice Student',
                'contact_email': 'alice@example.com',
                'cover_note': 'This cover note is definitely longer than twenty characters.',
                'resume': own_resume.pk,
                'status': Application.STATUS_ACCEPTED,
                'match_score': 100.0,
            })
            self.assertRedirects(res_ok, reverse('applications:mine'))
            app = Application.objects.get(vacancy=self.vacancy, student=self.student)
            self.assertEqual(app.status, Application.STATUS_SUBMITTED)
            self.assertFalse(app.share_match)
            self.assertIsNone(app.match_score)
            self.assertIsNone(app.match_checked_at)
            self.assertEqual(app.vacancy_title, self.vacancy.title)
            self.assertEqual(app.organization, self.profile_a.organization)

            # Withdraw and reapply WITH share_match=True -> reopens SAME row and copies newest analysis
            orig_pk = app.pk
            orig_ref = app.reference
            self.client.post(reverse('applications:withdraw', kwargs={'reference': app.reference}))
            app.refresh_from_db()
            self.assertEqual(app.status, Application.STATUS_WITHDRAWN)

            res_reapply = self.client.post(apply_url, {
                'applicant_name': 'Alice Updated',
                'contact_email': 'alice2@example.com',
                'cover_note': 'Reapplying after building a new portfolio project.',
                'share_match': True,
            })
            self.assertRedirects(res_reapply, reverse('applications:mine'))
            app.refresh_from_db()
            self.assertEqual(app.pk, orig_pk)
            self.assertEqual(app.reference, orig_ref)
            self.assertEqual(app.status, Application.STATUS_SUBMITTED)
            self.assertTrue(app.share_match)
            self.assertEqual(app.match_score, 87.5)
            self.assertIsNotNone(app.match_checked_at)
            self.assertEqual(app.match_checked_at.replace(microsecond=0), newest_analysis.created_at.replace(microsecond=0))

    def test_eligibility_rules_non_public_and_double_submit_integrity_error(self):
        # Non-public vacancy -> 404 on apply
        draft_v = Vacancy.objects.create(
            collaborator=self.profile_a,
            title='Draft Vacancy',
            job_role=self.role_backend,
            employment_type=Vacancy.EMPLOYMENT_INTERNSHIP,
            work_mode=Vacancy.MODE_REMOTE,
            experience_level=Vacancy.LEVEL_FRESHER,
            description='Draft only',
            accepts_applications=True,
            status=Vacancy.STATUS_DRAFT,
        )
        self.client.force_login(self.student)
        self.assertEqual(
            self.client.get(reverse('applications:apply', kwargs={'slug': draft_v.slug})).status_code,
            404,
        )

        # Cannot apply to vacancy with accepts_applications=False
        res_ext = self.client.post(
            reverse('applications:apply', kwargs={'slug': self.vacancy_ext_only.slug}),
            {
                'applicant_name': 'Alice',
                'contact_email': 'a@example.com',
                'cover_note': 'Twenty plus characters long cover note here.',
            },
        )
        self.assertRedirects(res_ext, reverse('vacancies:detail', kwargs={'slug': self.vacancy_ext_only.slug}))
        self.assertFalse(Application.objects.filter(vacancy=self.vacancy_ext_only).exists())

        # Cannot apply to own vacancy
        self.client.force_login(self.employer_a)
        res_own = self.client.post(
            reverse('applications:apply', kwargs={'slug': self.vacancy.slug}),
            {
                'applicant_name': 'Employer A',
                'contact_email': 'empa@example.com',
                'cover_note': 'Twenty plus characters long cover note here.',
            },
        )
        self.assertRedirects(res_own, reverse('vacancies:detail', kwargs={'slug': self.vacancy.slug}))
        self.assertFalse(Application.objects.filter(vacancy=self.vacancy, student=self.employer_a).exists())

        # Double-submit IntegrityError handled gracefully
        self.client.force_login(self.student)
        with patch.object(Application, 'save', side_effect=IntegrityError('duplicate')):
            res_dup = self.client.post(
                reverse('applications:apply', kwargs={'slug': self.vacancy.slug}),
                {
                    'applicant_name': 'Alice',
                    'contact_email': 'a@example.com',
                    'cover_note': 'Twenty plus characters long cover note here.',
                },
            )
        self.assertRedirects(res_dup, reverse('applications:mine'))

        # Max 15 applications per 24 hours
        for i in range(15):
            v = Vacancy.objects.create(
                collaborator=self.profile_a,
                title=f'Rate Limit Role {i}',
                job_role=self.role_backend,
                employment_type=Vacancy.EMPLOYMENT_INTERNSHIP,
                work_mode=Vacancy.MODE_REMOTE,
                experience_level=Vacancy.LEVEL_FRESHER,
                description='Role desc',
                accepts_applications=True,
                status=Vacancy.STATUS_OPEN,
            )
            Application.objects.create(
                vacancy=v,
                student=self.student,
                vacancy_title=v.title,
                organization=self.profile_a.organization,
                applicant_name='Alice',
                contact_email='a@example.com',
                cover_note='Twenty plus characters long cover note here.',
            )

        res_16 = self.client.post(
            reverse('applications:apply', kwargs={'slug': self.vacancy.slug}),
            {
                'applicant_name': 'Alice',
                'contact_email': 'a@example.com',
                'cover_note': 'Twenty plus characters long cover note here.',
            },
        )
        self.assertRedirects(res_16, reverse('vacancies:detail', kwargs={'slug': self.vacancy.slug}))
        self.assertFalse(Application.objects.filter(vacancy=self.vacancy, student=self.student).exists())

    def test_mine_view_isolation_constant_queries_and_withdraw_guards(self):
        v2 = Vacancy.objects.create(
            collaborator=self.profile_a,
            title='Closed Role',
            job_role=self.role_backend,
            employment_type=Vacancy.EMPLOYMENT_INTERNSHIP,
            work_mode=Vacancy.MODE_ONSITE,
            experience_level=Vacancy.LEVEL_FRESHER,
            description='Closed',
            accepts_applications=True,
            status=Vacancy.STATUS_CLOSED,
        )
        v3 = Vacancy.objects.create(
            collaborator=self.profile_a,
            title='Soon Removed Role',
            job_role=self.role_backend,
            employment_type=Vacancy.EMPLOYMENT_INTERNSHIP,
            work_mode=Vacancy.MODE_ONSITE,
            experience_level=Vacancy.LEVEL_FRESHER,
            description='Removed',
            accepts_applications=True,
            status=Vacancy.STATUS_OPEN,
        )

        a1 = Application.objects.create(
            vacancy=self.vacancy,
            student=self.student,
            vacancy_title=self.vacancy.title,
            organization='Alpha Tech',
            applicant_name='Alice',
            contact_email='a@example.com',
            cover_note='Cover note at least 20 characters long.',
        )
        Application.objects.create(
            vacancy=v2,
            student=self.student,
            vacancy_title='Closed Role',
            organization='Alpha Tech',
            applicant_name='Alice',
            contact_email='a@example.com',
            cover_note='Cover note at least 20 characters long.',
        )
        a_removed = Application.objects.create(
            vacancy=v3,
            student=self.student,
            vacancy_title='Soon Removed Role',
            organization='Alpha Tech',
            applicant_name='Alice',
            contact_email='a@example.com',
            cover_note='Cover note at least 20 characters long.',
        )
        v3.delete()

        # Other student's application never leaks and cannot be withdrawn
        other_app = Application.objects.create(
            vacancy=self.vacancy,
            student=self.other_student,
            vacancy_title=self.vacancy.title,
            organization='Alpha Tech',
            applicant_name='Bob Hidden',
            contact_email='bob_secret@example.com',
            cover_note='Bob private cover note content here.',
        )

        self.client.force_login(self.student)
        mine_url = reverse('applications:mine')
        res_mine = self.client.get(mine_url)
        self.assertEqual(res_mine.status_code, 200)
        self.assertContains(res_mine, 'What was shared')
        self.assertContains(res_mine, 'This vacancy was removed')
        self.assertContains(res_mine, 'This vacancy is now closed')
        self.assertNotContains(res_mine, 'Bob Hidden')

        # Constant queries regardless of row count (no query per row)
        with CaptureQueriesContext(connection) as ctx_multi:
            self.client.get(mine_url)
        a_removed.delete()
        with CaptureQueriesContext(connection) as ctx_fewer:
            self.client.get(mine_url)
        self.assertEqual(len(ctx_multi), len(ctx_fewer))

        # Withdraw is POST-only and owner-only
        self.assertEqual(
            self.client.get(reverse('applications:withdraw', kwargs={'reference': a1.reference})).status_code,
            405,
        )
        self.assertEqual(
            self.client.post(reverse('applications:withdraw', kwargs={'reference': other_app.reference})).status_code,
            404,
        )

    def test_employer_inbox_status_resume_download_and_withdrawal_privacy(self):
        with override_settings(MEDIA_ROOT=self.temp_dir):
            resume = self._create_resume(self.student, 'alice_cv.pdf', b'%PDF-1.4 secret-cv-bytes')
            other_resume = self._create_resume(self.other_student, 'bob_cv.pdf', b'%PDF-1.4 bob-bytes')

            app_active = Application.objects.create(
                vacancy=self.vacancy,
                student=self.student,
                vacancy_title=self.vacancy.title,
                organization=self.profile_a.organization,
                applicant_name='Alice Active',
                contact_email='alice.active@example.com',
                cover_note='Alice active cover note over twenty chars.',
                resume=resume,
                share_match=True,
                match_score=91.0,
            )
            app_withdrawn = Application.objects.create(
                vacancy=self.vacancy,
                student=self.other_student,
                vacancy_title=self.vacancy.title,
                organization=self.profile_a.organization,
                applicant_name='Bob WithdrawnSecretName',
                contact_email='bob.withdrawn.secret@example.com',
                cover_note='Bob withdrawn secret cover note content here.',
                resume=other_resume,
                status=Application.STATUS_WITHDRAWN,
            )

            inbox_url = reverse('applications:manage', kwargs={'slug': self.vacancy.slug})
            status_active_url = reverse('applications:employer_status', kwargs={'reference': app_active.reference})
            status_withdrawn_url = reverse('applications:employer_status', kwargs={'reference': app_withdrawn.reference})
            dl_active_url = reverse('applications:resume_download', kwargs={'reference': app_active.reference})
            dl_withdrawn_url = reverse('applications:resume_download', kwargs={'reference': app_withdrawn.reference})

            # Anonymous -> login; student -> apply; pending -> workspace
            self.assertEqual(self.client.get(inbox_url).status_code, 302)
            self.client.force_login(self.student)
            self.assertRedirects(self.client.get(inbox_url), reverse('collaborators:apply'))
            self.client.force_login(self.pending_user)
            self.assertRedirects(self.client.get(inbox_url), reverse('collaborators:workspace'))

            # Another approved collaborator gets 404 everywhere
            self.client.force_login(self.employer_b)
            self.assertEqual(self.client.get(inbox_url).status_code, 404)
            self.assertEqual(self.client.post(status_active_url, {'status': 'shortlisted'}).status_code, 404)
            self.assertEqual(self.client.get(dl_active_url).status_code, 404)

            # Owner sees active details, NEVER withdrawn name/email/note/resume
            self.client.force_login(self.employer_a)
            res_inbox = self.client.get(inbox_url)
            self.assertEqual(res_inbox.status_code, 200)
            self.assertContains(res_inbox, 'Alice Active')
            self.assertContains(res_inbox, 'alice.active@example.com')
            self.assertContains(res_inbox, 'Match: 91%')
            self.assertNotContains(res_inbox, 'Bob WithdrawnSecretName')
            self.assertNotContains(res_inbox, 'bob.withdrawn.secret@example.com')
            self.assertNotContains(res_inbox, 'Bob withdrawn secret cover note')
            self.assertNotContains(res_inbox, 'bob_cv.pdf')

            # Status update is POST-only, only EMPLOYER_STATUSES allowed, never changes withdrawn
            self.assertEqual(self.client.get(status_active_url).status_code, 405)
            self.client.post(status_active_url, {'status': Application.STATUS_WITHDRAWN})
            app_active.refresh_from_db()
            self.assertEqual(app_active.status, Application.STATUS_SUBMITTED)

            self.client.post(status_active_url, {'status': Application.STATUS_SHORTLISTED})
            app_active.refresh_from_db()
            self.assertEqual(app_active.status, Application.STATUS_SHORTLISTED)

            self.client.post(status_withdrawn_url, {'status': Application.STATUS_ACCEPTED})
            app_withdrawn.refresh_from_db()
            self.assertEqual(app_withdrawn.status, Application.STATUS_WITHDRAWN)

            # Resume download works as attachment for active, 404 for withdrawn or missing file
            res_dl = self.client.get(dl_active_url)
            self.assertEqual(res_dl.status_code, 200)
            self.assertIn('attachment;', res_dl['Content-Disposition'])
            body = b''.join(res_dl.streaming_content)
            if getattr(res_dl, 'file_to_stream', None) is not None:
                res_dl.file_to_stream.close()
            self.assertEqual(body, b'%PDF-1.4 secret-cv-bytes')

            self.assertEqual(self.client.get(dl_withdrawn_url).status_code, 404)

            # Missing file on disk -> 404
            os.remove(resume.file.path)
            self.assertEqual(self.client.get(dl_active_url).status_code, 404)

    def test_admin_is_read_only(self):
        ma = ApplicationAdmin(Application, AdminSite())
        req = self.factory.get('/admin/applications/application/')
        req.user = self.admin_user
        self.assertFalse(ma.has_add_permission(req))
        self.assertFalse(ma.has_change_permission(req))
        self.assertFalse(ma.has_delete_permission(req))

    def test_resume_media_url_returns_404_under_debug_true_while_other_media_serves(self):
        other_dir = os.path.join(self.temp_dir, 'other')
        resumes_dir = os.path.join(self.temp_dir, 'resumes', '2026', '12')
        os.makedirs(other_dir, exist_ok=True)
        os.makedirs(resumes_dir, exist_ok=True)

        other_file = os.path.join(other_dir, 'hello.txt')
        resume_file = os.path.join(resumes_dir, 'secret.pdf')
        with open(other_file, 'wb') as fp:
            fp.write(b'public-media-content')
        with open(resume_file, 'wb') as fp:
            fp.write(b'%PDF-secret')

        with override_settings(DEBUG=True, MEDIA_ROOT=self.temp_dir, MEDIA_URL='/media/'):
            importlib.reload(config.urls)
            clear_url_caches()
            try:
                res_resume = self.client.get('/media/resumes/2026/12/secret.pdf')
                self.assertEqual(res_resume.status_code, 404)

                res_resume_root = self.client.get('/media/resumes/')
                self.assertEqual(res_resume_root.status_code, 404)

                res_other = self.client.get('/media/other/hello.txt')
                self.assertEqual(res_other.status_code, 200)
                content = b''.join(res_other.streaming_content)
                if getattr(res_other, 'file_to_stream', None) is not None:
                    res_other.file_to_stream.close()
                self.assertEqual(content, b'public-media-content')
            finally:
                importlib.reload(config.urls)
                clear_url_caches()
