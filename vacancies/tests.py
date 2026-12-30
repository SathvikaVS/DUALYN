import datetime

from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from accounts.models import UserRole
from analysis.models import SkillAnalysis, SkillGap
from collaborators.models import CollaboratorProfile
from collaborators.services import approve_profile, reject_profile
from jobs.models import JobRole, JobSkill
from skills.models import Skill
from .admin import VacancyAdmin, hide_vacancies, restore_vacancies
from .models import Vacancy


class VacancyTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.factory = RequestFactory()
        self.today = timezone.localdate()

        self.python, _ = Skill.objects.get_or_create(name='Python')
        self.django_skill, _ = Skill.objects.get_or_create(name='Django')
        self.docker, _ = Skill.objects.get_or_create(name='Docker')

        self.role_backend, _ = JobRole.objects.get_or_create(title='Backend Engineer')
        JobSkill.objects.get_or_create(job_role=self.role_backend, skill=self.python, defaults={'importance_weight': 5})
        JobSkill.objects.get_or_create(job_role=self.role_backend, skill=self.django_skill, defaults={'importance_weight': 4})
        JobSkill.objects.get_or_create(job_role=self.role_backend, skill=self.docker, defaults={'importance_weight': 2})

        self.role_data, _ = JobRole.objects.get_or_create(title='Data Analyst')

        # Approved public collaborator A
        self.user_a = User.objects.create_user('collab_a', 'colla@private.example.com', 'pass12345')
        self.profile_a = CollaboratorProfile.objects.create(
            user=self.user_a,
            collaborator_type=CollaboratorProfile.TYPE_COMPANY,
            organization='Acme Engineering',
            display_name='Acme Hiring',
            headline='Building cloud backends',
            is_public=True,
        )
        approve_profile(self.profile_a)

        # Approved hidden collaborator B (is_public=False)
        self.user_b = User.objects.create_user('collab_b', 'collb@private.example.com', 'pass12345')
        self.profile_b = CollaboratorProfile.objects.create(
            user=self.user_b,
            collaborator_type=CollaboratorProfile.TYPE_PROFESSOR,
            organization='Stealth Lab',
            display_name='Prof Stealth',
            headline='Research lab',
            is_public=False,
        )
        approve_profile(self.profile_b)

        # Pending collaborator
        self.user_pending = User.objects.create_user('collab_pend', 'pend@private.example.com', 'pass12345')
        self.profile_pending = CollaboratorProfile.objects.create(
            user=self.user_pending,
            collaborator_type=CollaboratorProfile.TYPE_COMPANY,
            organization='Pending Corp',
            display_name='Pending Team',
            headline='Pending org',
        )

        # Rejected collaborator
        self.user_rejected = User.objects.create_user('collab_rej', 'rej@private.example.com', 'pass12345')
        self.profile_rejected = CollaboratorProfile.objects.create(
            user=self.user_rejected,
            collaborator_type=CollaboratorProfile.TYPE_COMPANY,
            organization='Rejected Corp',
            display_name='Rejected Team',
            headline='Rejected org',
        )
        reject_profile(self.profile_rejected)

        # Students
        self.student = User.objects.create_user('vac_student', 'stud@private.example.com', 'pass12345')
        UserRole.objects.create(user=self.student, role=UserRole.STUDENT)

        self.other_student = User.objects.create_user('other_student', 'other@private.example.com', 'pass12345')
        UserRole.objects.create(user=self.other_student, role=UserRole.STUDENT)

        self.admin_user = User.objects.create_superuser('vac_admin', 'vadmin@private.example.com', 'pass12345')
        UserRole.objects.create(user=self.admin_user, role=UserRole.ADMIN, is_verified=True)

    def _create_vacancy(
        self,
        collaborator=None,
        title='Backend Developer Intern',
        job_role=None,
        employment_type=Vacancy.EMPLOYMENT_INTERNSHIP,
        work_mode=Vacancy.MODE_REMOTE,
        experience_level=Vacancy.LEVEL_FRESHER,
        location='Remote',
        compensation='$30/hr',
        description='Work on distributed Python services.',
        requirements='Python basics',
        apply_url='https://careers.example.com/apply',
        deadline=None,
        status=Vacancy.STATUS_OPEN,
        admin_hidden=False,
    ):
        return Vacancy.objects.create(
            collaborator=collaborator or self.profile_a,
            title=title,
            job_role=job_role if job_role is not None else self.role_backend,
            employment_type=employment_type,
            work_mode=work_mode,
            experience_level=experience_level,
            location=location,
            compensation=compensation,
            description=description,
            requirements=requirements,
            apply_url=apply_url,
            deadline=deadline,
            status=status,
            admin_hidden=admin_hidden,
        )

    def test_slug_stability_published_at_and_public_queryset_rules(self):
        # Draft has no published_at; becomes set once when opened and never overwritten on close/reopen
        v_draft = self._create_vacancy(title='Systems Role', status=Vacancy.STATUS_DRAFT)
        self.assertIsNone(v_draft.published_at)
        self.assertTrue(v_draft.slug.startswith(slugify('Systems Role')[:60] + '-'))
        original_slug = v_draft.slug

        v_draft.status = Vacancy.STATUS_OPEN
        v_draft.save()
        v_draft.refresh_from_db()
        first_published_at = v_draft.published_at
        self.assertIsNotNone(first_published_at)

        v_draft.title = 'Renamed Systems Role'
        v_draft.status = Vacancy.STATUS_CLOSED
        v_draft.save()
        v_draft.status = Vacancy.STATUS_OPEN
        v_draft.save()
        v_draft.refresh_from_db()
        self.assertEqual(v_draft.slug, original_slug)
        self.assertEqual(v_draft.published_at, first_published_at)

        # public() rules
        v_draft_only = self._create_vacancy(status=Vacancy.STATUS_DRAFT)
        v_closed = self._create_vacancy(status=Vacancy.STATUS_CLOSED)
        v_hidden = self._create_vacancy(status=Vacancy.STATUS_OPEN, admin_hidden=True)
        v_expired = self._create_vacancy(
            status=Vacancy.STATUS_OPEN,
            deadline=self.today - datetime.timedelta(days=1),
        )
        v_pending_owner = self._create_vacancy(collaborator=self.profile_pending, status=Vacancy.STATUS_OPEN)
        v_rej_owner = self._create_vacancy(collaborator=self.profile_rejected, status=Vacancy.STATUS_OPEN)
        v_today_deadline = self._create_vacancy(status=Vacancy.STATUS_OPEN, deadline=self.today)
        v_no_deadline = self._create_vacancy(status=Vacancy.STATUS_OPEN, deadline=None)

        public_ids = set(Vacancy.objects.public().values_list('pk', flat=True))
        self.assertIn(v_draft.pk, public_ids)
        self.assertIn(v_today_deadline.pk, public_ids)
        self.assertIn(v_no_deadline.pk, public_ids)
        self.assertNotIn(v_draft_only.pk, public_ids)
        self.assertNotIn(v_closed.pk, public_ids)
        self.assertNotIn(v_hidden.pk, public_ids)
        self.assertNotIn(v_expired.pk, public_ids)
        self.assertNotIn(v_pending_owner.pk, public_ids)
        self.assertNotIn(v_rej_owner.pk, public_ids)

    def test_directory_filters_pagination_escaping_match_chip_and_constant_queries(self):
        # Create 15 public vacancies (14 matching role_data -> 2 pages + 1 role_backend)
        v1 = self._create_vacancy(
            title='<script>alert(1)</script>Alpha ML',
            job_role=self.role_backend,
            employment_type=Vacancy.EMPLOYMENT_RESEARCH,
            work_mode=Vacancy.MODE_HYBRID,
            experience_level=Vacancy.LEVEL_JUNIOR,
            location='Chennai',
            description='Deep learning pipeline work',
        )
        for i in range(2, 16):
            self._create_vacancy(
                title=f'Standard Role {i:02d}',
                job_role=self.role_data,
                employment_type=Vacancy.EMPLOYMENT_FULL_TIME,
                work_mode=Vacancy.MODE_REMOTE,
                experience_level=Vacancy.LEVEL_FRESHER,
                location='Remote',
            )

        # Student analysis for role_backend (newer score=82 overrides older score=40)
        SkillAnalysis.objects.create(student=self.student, job_role=self.role_backend, readiness_score=40.0)
        SkillAnalysis.objects.create(student=self.student, job_role=self.role_backend, readiness_score=82.0)

        dir_url = reverse('vacancies:directory')

        # Anonymous sees no match chip & HTML escaped
        res_anon = self.client.get(dir_url)
        self.assertEqual(res_anon.status_code, 200)
        self.assertEqual(len(res_anon.context['vacancies']), 12)
        self.assertNotContains(res_anon, 'Your match')
        self.assertNotContains(res_anon, self.user_a.email)

        # Pagination + junk pages safe + filters preserved in pagination links
        res_filtered = self.client.get(f'{dir_url}?type=full_time&mode=remote&level=fresher&role={self.role_data.pk}&page=999')
        self.assertEqual(res_filtered.status_code, 200)
        self.assertEqual(res_filtered.context['page_obj'].number, 2)
        self.assertEqual(len(res_filtered.context['vacancies']), 2)
        self.assertContains(res_filtered, 'type=full_time&mode=remote&level=fresher')

        self.assertEqual(self.client.get(f'{dir_url}?page=junk&type=bogus&mode=bogus&level=bogus&role=abc').status_code, 200)

        # Query filters (q across title/org/location/role/description) and escaping
        res_q = self.client.get(f'{dir_url}?q=Chennai&type=research&mode=hybrid&level=junior&role={self.role_backend.pk}')
        self.assertEqual(res_q.status_code, 200)
        self.assertEqual([v.pk for v in res_q.context['vacancies']], [v1.pk])
        html_q = res_q.content.decode('utf-8')
        self.assertNotIn('<script>alert(1)</script>', html_q)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html_q)

        # Collaborator (company) user does NOT see student match chip
        self.client.force_login(self.user_a)
        res_comp = self.client.get(dir_url)
        self.assertNotContains(res_comp, 'Your match')

        # Logged-in student sees newest match chip AND query count is constant regardless of vacancy count
        self.client.force_login(self.student)
        res_stud = self.client.get(f'{dir_url}?q=Alpha')
        self.assertContains(res_stud, 'Your match 82%')

        # Compare query count for 1 result vs 12 results on the page
        with CaptureQueriesContext(connection) as ctx_small:
            self.client.get(f'{dir_url}?q=Alpha')
        with CaptureQueriesContext(connection) as ctx_full:
            self.client.get(dir_url)
        self.assertEqual(len(ctx_small), len(ctx_full))

    def test_detail_visibility_owner_preview_per_skill_status_and_privacy(self):
        v_hidden_owner_prof = self._create_vacancy(
            collaborator=self.profile_b,  # approved, is_public=False
            title='Stealth Research Role',
            status=Vacancy.STATUS_OPEN,
        )
        v_draft = self._create_vacancy(
            collaborator=self.profile_a,
            title='Secret Draft Role',
            status=Vacancy.STATUS_DRAFT,
        )

        # Non-public draft returns 404 for anonymous and other users, 200 with Preview for owner
        draft_url = reverse('vacancies:detail', kwargs={'slug': v_draft.slug})
        self.assertEqual(self.client.get(draft_url).status_code, 404)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(draft_url).status_code, 404)
        self.client.force_login(self.user_b)
        self.assertEqual(self.client.get(draft_url).status_code, 404)

        self.client.force_login(self.user_a)
        res_preview = self.client.get(draft_url)
        self.assertEqual(res_preview.status_code, 200)
        self.assertContains(res_preview, 'Preview mode')

        # Company name link only when collaborator profile is public
        res_stealth = self.client.get(reverse('vacancies:detail', kwargs={'slug': v_hidden_owner_prof.slug}))
        self.assertEqual(res_stealth.status_code, 200)
        self.assertContains(res_stealth, 'Stealth Lab')
        self.assertNotContains(res_stealth, reverse('collaborators:detail', kwargs={'slug': self.profile_b.slug}))

        v_public = self._create_vacancy(collaborator=self.profile_a, title='Public Dev Role', status=Vacancy.STATUS_OPEN)
        res_pub = self.client.get(reverse('vacancies:detail', kwargs={'slug': v_public.slug}))
        self.assertContains(res_pub, reverse('collaborators:detail', kwargs={'slug': self.profile_a.slug}))
        self.assertContains(res_pub, 'rel="noopener noreferrer nofollow ugc"')
        self.assertNotContains(res_pub, self.user_a.email)

        # Other student's analysis never leaks to vac_student
        other_a = SkillAnalysis.objects.create(student=self.other_student, job_role=self.role_backend, readiness_score=99.0)
        SkillGap.objects.create(analysis=other_a, skill=self.python, status='covered', priority='high')

        self.client.force_login(self.student)
        res_no_check = self.client.get(reverse('vacancies:detail', kwargs={'slug': v_public.slug}))
        self.assertNotContains(res_no_check, '99%')
        self.assertNotContains(res_no_check, 'Demonstrated')

        # Own newest analysis statuses appear per skill
        old_a = SkillAnalysis.objects.create(student=self.student, job_role=self.role_backend, readiness_score=33.0)
        SkillGap.objects.create(analysis=old_a, skill=self.python, status='missing', priority='high')

        new_a = SkillAnalysis.objects.create(student=self.student, job_role=self.role_backend, readiness_score=77.0)
        SkillGap.objects.create(analysis=new_a, skill=self.python, status='covered', priority='high')
        SkillGap.objects.create(analysis=new_a, skill=self.django_skill, status='missing', priority='high')

        res_own = self.client.get(reverse('vacancies:detail', kwargs={'slug': v_public.slug}))
        self.assertContains(res_own, '77%')
        self.assertContains(res_own, 'Demonstrated')
        self.assertContains(res_own, 'Missing from Resume')

    def test_check_match_flow_and_immutability(self):
        v_open = self._create_vacancy(title='Matchable Role', status=Vacancy.STATUS_OPEN)
        v_draft = self._create_vacancy(title='Draft Role', status=Vacancy.STATUS_DRAFT)
        v_no_role = Vacancy.objects.create(
            collaborator=self.profile_a,
            title='Roleless Opening',
            job_role=None,
            employment_type=Vacancy.EMPLOYMENT_CONTRACT,
            work_mode=Vacancy.MODE_ONSITE,
            experience_level=Vacancy.LEVEL_MID,
            description='No target role attached',
            apply_url='https://example.com/apply',
            status=Vacancy.STATUS_OPEN,
        )

        # Anonymous redirected
        self.assertEqual(
            self.client.post(reverse('vacancies:check_match', kwargs={'slug': v_open.slug})).status_code,
            302,
        )

        self.client.force_login(self.student)
        # GET rejected (405)
        self.assertEqual(
            self.client.get(reverse('vacancies:check_match', kwargs={'slug': v_open.slug})).status_code,
            405,
        )

        # Non-public vacancy -> 404 even if owner calls check_match
        self.client.force_login(self.user_a)
        self.assertEqual(
            self.client.post(reverse('vacancies:check_match', kwargs={'slug': v_draft.slug})).status_code,
            404,
        )

        self.client.force_login(self.student)
        earlier = SkillAnalysis.objects.create(student=self.student, job_role=self.role_backend, readiness_score=12.5)

        # No role -> message and no analysis created
        res_no_role = self.client.post(
            reverse('vacancies:check_match', kwargs={'slug': v_no_role.slug}),
            follow=True,
        )
        self.assertRedirects(res_no_role, reverse('vacancies:detail', kwargs={'slug': v_no_role.slug}))
        self.assertEqual(SkillAnalysis.objects.filter(student=self.student).count(), 1)

        # Valid check_match creates a NEW analysis and keeps earlier snapshot untouched
        res_match = self.client.post(reverse('vacancies:check_match', kwargs={'slug': v_open.slug}))
        self.assertEqual(res_match.status_code, 302)
        self.assertEqual(SkillAnalysis.objects.filter(student=self.student).count(), 2)
        new_analysis = SkillAnalysis.objects.filter(student=self.student).exclude(pk=earlier.pk).get()
        self.assertEqual(res_match.url, reverse('analysis:report', kwargs={'pk': new_analysis.pk}))
        earlier.refresh_from_db()
        self.assertEqual(earlier.readiness_score, 12.5)

    def test_manage_access_gates_and_workspace_button(self):
        manage_url = reverse('vacancies:manage')
        create_url = reverse('vacancies:create')

        # Anonymous -> login
        self.assertEqual(self.client.get(manage_url).status_code, 302)
        self.assertEqual(self.client.get(create_url).status_code, 302)

        # No CollaboratorProfile -> collaborators:apply
        self.client.force_login(self.student)
        self.assertRedirects(self.client.get(manage_url), reverse('collaborators:apply'))
        self.assertRedirects(self.client.get(create_url), reverse('collaborators:apply'))

        # Pending -> collaborators:workspace (and no Manage vacancies button on workspace)
        self.client.force_login(self.user_pending)
        self.assertRedirects(self.client.get(manage_url), reverse('collaborators:workspace'))
        ws_pend = self.client.get(reverse('collaborators:workspace'))
        self.assertNotContains(ws_pend, 'Manage vacancies')

        # Rejected -> collaborators:workspace (and no Manage vacancies button)
        self.client.force_login(self.user_rejected)
        self.assertRedirects(self.client.get(manage_url), reverse('collaborators:workspace'))
        ws_rej = self.client.get(reverse('collaborators:workspace'))
        self.assertNotContains(ws_rej, 'Manage vacancies')

        # Approved -> 200 and Manage vacancies button present
        self.client.force_login(self.user_a)
        self.assertEqual(self.client.get(manage_url).status_code, 200)
        ws_app = self.client.get(reverse('collaborators:workspace'))
        self.assertContains(ws_app, 'Manage vacancies')

    def test_owner_crud_isolation_validation_and_limits(self):
        self.client.force_login(self.user_a)
        create_url = reverse('vacancies:create')

        # Reject bad URLs and past deadline
        for bad_url in ('javascript:alert(1)', 'ftp://files.example.com/a', 'data:text/html,hi'):
            res_bad_url = self.client.post(create_url, {
                'title': 'Bad URL Role',
                'job_role': self.role_backend.pk,
                'employment_type': Vacancy.EMPLOYMENT_FULL_TIME,
                'work_mode': Vacancy.MODE_REMOTE,
                'experience_level': Vacancy.LEVEL_JUNIOR,
                'description': 'Desc',
                'apply_url': bad_url,
                'status': Vacancy.STATUS_OPEN,
            })
            self.assertEqual(res_bad_url.status_code, 200)
            self.assertFalse(Vacancy.objects.filter(title='Bad URL Role').exists())

        res_past_deadline = self.client.post(create_url, {
            'title': 'Past Deadline Role',
            'job_role': self.role_backend.pk,
            'employment_type': Vacancy.EMPLOYMENT_FULL_TIME,
            'work_mode': Vacancy.MODE_REMOTE,
            'experience_level': Vacancy.LEVEL_JUNIOR,
            'description': 'Desc',
            'apply_url': 'https://example.com/apply',
            'deadline': (self.today - datetime.timedelta(days=1)).isoformat(),
            'status': Vacancy.STATUS_OPEN,
        })
        self.assertEqual(res_past_deadline.status_code, 200)
        self.assertFalse(Vacancy.objects.filter(title='Past Deadline Role').exists())

        # Create valid vacancy while attempting mass-assignment of collaborator/admin_hidden/slug
        res_create = self.client.post(create_url, {
            'title': 'Cloud Intern',
            'job_role': self.role_backend.pk,
            'employment_type': Vacancy.EMPLOYMENT_INTERNSHIP,
            'work_mode': Vacancy.MODE_HYBRID,
            'experience_level': Vacancy.LEVEL_FRESHER,
            'description': 'Cloud systems internship',
            'apply_url': 'https://example.com/cloud',
            'deadline': (self.today + datetime.timedelta(days=10)).isoformat(),
            'status': Vacancy.STATUS_OPEN,
            'collaborator': self.profile_b.pk,
            'admin_hidden': True,
            'slug': 'hijacked-slug',
        })
        self.assertRedirects(res_create, reverse('vacancies:manage'))
        vac = Vacancy.objects.get(title='Cloud Intern')
        self.assertEqual(vac.collaborator, self.profile_a)
        self.assertFalse(vac.admin_hidden)
        self.assertNotEqual(vac.slug, 'hijacked-slug')

        # Edit existing vacancy whose deadline is now in the past (unchanged deadline succeeds!)
        vac.deadline = self.today - datetime.timedelta(days=2)
        vac.save()
        res_edit = self.client.post(reverse('vacancies:edit', kwargs={'slug': vac.slug}), {
            'title': 'Cloud Intern Updated',
            'job_role': self.role_backend.pk,
            'employment_type': Vacancy.EMPLOYMENT_INTERNSHIP,
            'work_mode': Vacancy.MODE_HYBRID,
            'experience_level': Vacancy.LEVEL_FRESHER,
            'description': 'Updated desc',
            'apply_url': 'https://example.com/cloud',
            'deadline': (self.today - datetime.timedelta(days=2)).isoformat(),
            'status': Vacancy.STATUS_CLOSED,
        })
        self.assertRedirects(res_edit, reverse('vacancies:manage'))
        vac.refresh_from_db()
        self.assertEqual(vac.title, 'Cloud Intern Updated')
        self.assertEqual(vac.status, Vacancy.STATUS_CLOSED)

        # Cannot reopen expired vacancy via status_view
        self.client.post(
            reverse('vacancies:status', kwargs={'slug': vac.slug}),
            {'status': Vacancy.STATUS_OPEN},
        )
        vac.refresh_from_db()
        self.assertEqual(vac.status, Vacancy.STATUS_CLOSED)

        # GET on status/delete rejected with 405; invalid status rejected
        self.assertEqual(self.client.get(reverse('vacancies:status', kwargs={'slug': vac.slug})).status_code, 405)
        self.assertEqual(self.client.get(reverse('vacancies:delete', kwargs={'slug': vac.slug})).status_code, 405)
        self.client.post(reverse('vacancies:status', kwargs={'slug': vac.slug}), {'status': 'invalid_state'})
        vac.refresh_from_db()
        self.assertEqual(vac.status, Vacancy.STATUS_CLOSED)

        # 25 OPEN vacancy limit enforced in create form and status view
        for i in range(25):
            self._create_vacancy(title=f'Open Slot {i}', status=Vacancy.STATUS_OPEN)
        res_26 = self.client.post(create_url, {
            'title': '26th Open Slot',
            'job_role': self.role_backend.pk,
            'employment_type': Vacancy.EMPLOYMENT_FULL_TIME,
            'work_mode': Vacancy.MODE_REMOTE,
            'experience_level': Vacancy.LEVEL_MID,
            'description': 'Should be blocked by limit',
            'apply_url': 'https://example.com/26',
            'status': Vacancy.STATUS_OPEN,
        })
        self.assertEqual(res_26.status_code, 200)
        self.assertFalse(Vacancy.objects.filter(title='26th Open Slot').exists())

        draft_26 = self._create_vacancy(title='Draft 26', status=Vacancy.STATUS_DRAFT)
        self.client.post(
            reverse('vacancies:status', kwargs={'slug': draft_26.slug}),
            {'status': Vacancy.STATUS_OPEN},
        )
        draft_26.refresh_from_db()
        self.assertEqual(draft_26.status, Vacancy.STATUS_DRAFT)

        # Cross-collaborator isolation: user_b gets 404 on user_a's edit/status/delete
        self.client.force_login(self.user_b)
        self.assertEqual(self.client.get(reverse('vacancies:edit', kwargs={'slug': vac.slug})).status_code, 404)
        self.assertEqual(self.client.post(reverse('vacancies:status', kwargs={'slug': vac.slug}), {'status': 'open'}).status_code, 404)
        self.assertEqual(self.client.post(reverse('vacancies:delete', kwargs={'slug': vac.slug})).status_code, 404)
        self.assertTrue(Vacancy.objects.filter(pk=vac.pk).exists())

        # Owner can delete own vacancy
        self.client.force_login(self.user_a)
        res_del = self.client.post(reverse('vacancies:delete', kwargs={'slug': vac.slug}))
        self.assertRedirects(res_del, reverse('vacancies:manage'))
        self.assertFalse(Vacancy.objects.filter(pk=vac.pk).exists())

    def test_admin_hide_and_restore_actions(self):
        vac = self._create_vacancy(title='Admin Moderation Target', status=Vacancy.STATUS_OPEN)
        ma = VacancyAdmin(Vacancy, AdminSite())
        req = self.factory.post('/admin/vacancies/vacancy/')
        req.user = self.admin_user

        hide_vacancies(ma, req, Vacancy.objects.filter(pk=vac.pk))
        vac.refresh_from_db()
        self.assertTrue(vac.admin_hidden)
        self.assertFalse(Vacancy.objects.public().filter(pk=vac.pk).exists())

        restore_vacancies(ma, req, Vacancy.objects.filter(pk=vac.pk))
        vac.refresh_from_db()
        self.assertFalse(vac.admin_hidden)
        self.assertTrue(Vacancy.objects.public().filter(pk=vac.pk).exists())

    def test_vacancy_form_accepts_applications_or_apply_url_and_detail_apply_card_states(self):
        from applications.models import Application

        self.client.force_login(self.user_a)
        create_url = reverse('vacancies:create')

        # Neither apply_url nor accepts_applications -> rejected
        res_neither = self.client.post(create_url, {
            'title': 'Missing Both Ways',
            'job_role': self.role_backend.pk,
            'employment_type': Vacancy.EMPLOYMENT_INTERNSHIP,
            'work_mode': Vacancy.MODE_REMOTE,
            'experience_level': Vacancy.LEVEL_FRESHER,
            'description': 'Role description',
            'apply_url': '',
            'status': Vacancy.STATUS_OPEN,
        })
        self.assertEqual(res_neither.status_code, 200)
        self.assertFalse(Vacancy.objects.filter(title='Missing Both Ways').exists())

        # accepts_applications=True without apply_url -> valid
        res_dualyn_only = self.client.post(create_url, {
            'title': 'DUALYN Native Internship',
            'job_role': self.role_backend.pk,
            'employment_type': Vacancy.EMPLOYMENT_INTERNSHIP,
            'work_mode': Vacancy.MODE_REMOTE,
            'experience_level': Vacancy.LEVEL_FRESHER,
            'description': 'Apply directly on DUALYN.',
            'accepts_applications': True,
            'apply_url': '',
            'status': Vacancy.STATUS_OPEN,
        })
        self.assertRedirects(res_dualyn_only, reverse('vacancies:manage'))
        vac = Vacancy.objects.get(title='DUALYN Native Internship')
        self.assertTrue(vac.accepts_applications)
        self.assertEqual(vac.apply_url, '')

        # Owner sees "See applications" on detail card
        detail_url = reverse('vacancies:detail', kwargs={'slug': vac.slug})
        res_owner = self.client.get(detail_url)
        self.assertContains(res_owner, 'See applications')

        # Anonymous sees "Sign in to apply"
        self.client.logout()
        res_anon = self.client.get(detail_url)
        self.assertContains(res_anon, 'Sign in to apply')

        # Student sees "Apply on DUALYN"
        self.client.force_login(self.student)
        res_stud = self.client.get(detail_url)
        self.assertContains(res_stud, 'Apply on DUALYN')

        # Student with active application sees "You applied" + status, plus manage counts exclude withdrawn
        app = Application.objects.create(
            vacancy=vac,
            student=self.student,
            vacancy_title=vac.title,
            organization=self.profile_a.organization,
            applicant_name='Vac Student',
            contact_email='stud@private.example.com',
            cover_note='I am very interested in this internship role.',
            status=Application.STATUS_SUBMITTED,
        )
        res_applied = self.client.get(detail_url)
        self.assertContains(res_applied, 'You applied')
        self.assertContains(res_applied, 'Submitted')

        # Withdrawn application by other_student is excluded from manage counts
        Application.objects.create(
            vacancy=vac,
            student=self.other_student,
            vacancy_title=vac.title,
            organization=self.profile_a.organization,
            applicant_name='Other Student',
            contact_email='other@private.example.com',
            cover_note='Withdrawn application should not be counted.',
            status=Application.STATUS_WITHDRAWN,
        )
        self.client.force_login(self.user_a)
        res_manage = self.client.get(reverse('vacancies:manage'))
        self.assertContains(res_manage, '1 application · 1 new')

        # If apply_url is also set, external link shows alongside Apply on DUALYN
        vac.apply_url = 'https://careers.example.com/native-plus-ext'
        vac.save()
        self.client.force_login(self.other_student)
        res_both = self.client.get(detail_url)
        self.assertContains(res_both, 'Apply on DUALYN')
        self.assertContains(res_both, 'Apply externally')
