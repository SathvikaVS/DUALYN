from unittest.mock import patch

from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import User
from django.db import IntegrityError
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.utils.text import slugify

from accounts.models import UserRole
from skills.models import Skill
from .admin import CollaboratorProfileAdmin, approve_profiles, reject_profiles
from .models import CollaboratorProfile
from .services import approve_profile, reject_profile


class CollaboratorsTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.factory = RequestFactory()

        self.skills = []
        for i in range(1, 15):
            skill, _ = Skill.objects.get_or_create(name=f'CollabSkill{i:02d}')
            self.skills.append(skill)
        self.python_skill, _ = Skill.objects.get_or_create(name='Python')

        self.admin_user = User.objects.create_superuser('collab_admin', 'admin_secret@example.com', 'pass12345')
        UserRole.objects.create(user=self.admin_user, role=UserRole.ADMIN, is_verified=True)

    def _make_user(self, username, role=UserRole.STUDENT):
        user = User.objects.create_user(username, f'{username}_private@example.com', 'pass12345')
        UserRole.objects.create(user=user, role=role)
        return user

    def _make_profile(
        self,
        user,
        collab_type=CollaboratorProfile.TYPE_COMPANY,
        organization='Acme Labs',
        display_name='Acme Team',
        headline='Building developer tools',
        status=CollaboratorProfile.STATUS_PENDING,
        is_public=True,
        website='https://example.com',
        about='',
    ):
        profile = CollaboratorProfile.objects.create(
            user=user,
            collaborator_type=collab_type,
            organization=organization,
            display_name=display_name,
            headline=headline,
            about=about,
            website=website,
            location='Remote',
            is_public=is_public,
        )
        if status == CollaboratorProfile.STATUS_APPROVED:
            approve_profile(profile)
        elif status == CollaboratorProfile.STATUS_REJECTED:
            reject_profile(profile)
        return profile

    def test_slug_uniqueness_format_and_stability(self):
        u1 = self._make_user('slug_u1')
        u2 = self._make_user('slug_u2')
        p1 = self._make_profile(u1, organization='Same Org Name')
        p2 = self._make_profile(u2, organization='Same Org Name')

        expected_prefix = slugify('Same Org Name')[:60] + '-'
        self.assertTrue(p1.slug.startswith(expected_prefix))
        self.assertTrue(p2.slug.startswith(expected_prefix))
        self.assertNotEqual(p1.slug, p2.slug)

        original_slug = p1.slug
        p1.organization = 'Completely Different Org'
        p1.display_name = 'New Name'
        p1.save()
        p1.refresh_from_db()
        self.assertEqual(p1.slug, original_slug)

    def test_public_queryset_excludes_pending_rejected_and_hidden(self):
        u_pub = self._make_user('q_pub')
        u_pend = self._make_user('q_pend')
        u_rej = self._make_user('q_rej')
        u_hid = self._make_user('q_hid')

        p_pub = self._make_profile(u_pub, status=CollaboratorProfile.STATUS_APPROVED, is_public=True)
        p_pend = self._make_profile(u_pend, status=CollaboratorProfile.STATUS_PENDING, is_public=True)
        p_rej = self._make_profile(u_rej, status=CollaboratorProfile.STATUS_REJECTED, is_public=True)
        p_hid = self._make_profile(u_hid, status=CollaboratorProfile.STATUS_APPROVED, is_public=False)

        public_ids = list(CollaboratorProfile.objects.public().values_list('pk', flat=True))
        self.assertEqual(public_ids, [p_pub.pk])
        self.assertNotIn(p_pend.pk, public_ids)
        self.assertNotIn(p_rej.pk, public_ids)
        self.assertNotIn(p_hid.pk, public_ids)

    def test_services_sync_user_role_and_never_downgrade_admin(self):
        # Company user without pre-existing UserRole row
        comp_user = User.objects.create_user('no_role_comp', 'comp_sec@example.com', 'pass12345')
        comp_profile = self._make_profile(
            comp_user,
            collab_type=CollaboratorProfile.TYPE_COMPANY,
            organization='Beta Corp',
        )
        approve_profile(comp_profile)
        comp_profile.refresh_from_db()
        self.assertEqual(comp_profile.status, CollaboratorProfile.STATUS_APPROVED)
        self.assertIsNotNone(comp_profile.approved_at)

        comp_role = UserRole.objects.get(user=comp_user)
        self.assertEqual(comp_role.role, UserRole.COMPANY)
        self.assertEqual(comp_role.organization, 'Beta Corp')
        self.assertTrue(comp_role.is_verified)

        reject_profile(comp_profile)
        comp_profile.refresh_from_db()
        comp_role.refresh_from_db()
        self.assertEqual(comp_profile.status, CollaboratorProfile.STATUS_REJECTED)
        self.assertEqual(comp_role.role, UserRole.STUDENT)
        self.assertFalse(comp_role.is_verified)

        # Professor sync
        prof_user = self._make_user('prof_sync')
        prof_profile = self._make_profile(
            prof_user,
            collab_type=CollaboratorProfile.TYPE_PROFESSOR,
            organization='MIT Lab',
        )
        approve_profile(prof_profile)
        prof_role = UserRole.objects.get(user=prof_user)
        self.assertEqual(prof_role.role, UserRole.PROFESSOR)
        self.assertEqual(prof_role.organization, 'MIT Lab')
        self.assertTrue(prof_role.is_verified)

        # Admin is never downgraded by approve_profile or reject_profile
        admin_profile = self._make_profile(
            self.admin_user,
            collab_type=CollaboratorProfile.TYPE_COMPANY,
            organization='Core Team',
        )
        approve_profile(admin_profile)
        self.admin_user.role_profile.refresh_from_db()
        self.assertEqual(self.admin_user.role_profile.role, UserRole.ADMIN)
        self.assertEqual(self.admin_user.role_profile.organization, 'Core Team')
        self.assertTrue(self.admin_user.role_profile.is_verified)

        reject_profile(admin_profile)
        self.admin_user.role_profile.refresh_from_db()
        self.assertEqual(self.admin_user.role_profile.role, UserRole.ADMIN)

    def test_directory_filtering_search_pagination_escaping_and_privacy(self):
        # Create 13 approved public profiles (12 companies, 1 professor) + non-public profiles
        for i in range(1, 13):
            u = self._make_user(f'dir_comp_{i}')
            p = self._make_profile(
                u,
                collab_type=CollaboratorProfile.TYPE_COMPANY,
                organization=f'CompanyOrg {i:02d}',
                display_name=f'CompanyDisplay {i:02d}',
                headline='Python cloud engineering' if i == 1 else f'Headline {i}',
                status=CollaboratorProfile.STATUS_APPROVED,
                about='<script>alert("xss")</script>' if i == 1 else '',
            )
            if i == 1:
                # Matches query 'Python' in both headline and skill
                p.focus_skills.add(self.python_skill, self.skills[0])

        prof_u = self._make_user('dir_prof_1')
        prof_p = self._make_profile(
            prof_u,
            collab_type=CollaboratorProfile.TYPE_PROFESSOR,
            organization='University AI Lab',
            display_name='<script>alert("name_xss")</script>Prof Ada',
            headline='Researching compilers and <img src=x onerror=alert(1)>',
            status=CollaboratorProfile.STATUS_APPROVED,
        )
        prof_p.focus_skills.add(self.python_skill)

        # Hidden / pending should not show in directory
        hidden_u = self._make_user('dir_hidden')
        self._make_profile(
            hidden_u,
            organization='HiddenSecretOrg',
            status=CollaboratorProfile.STATUS_APPROVED,
            is_public=False,
        )

        dir_url = reverse('collaborators:directory')
        res = self.client.get(dir_url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['total_count'], 13)
        self.assertEqual(res.context['company_count'], 12)
        self.assertEqual(res.context['professor_count'], 1)
        self.assertEqual(len(res.context['profiles']), 12)
        self.assertNotContains(res, 'HiddenSecretOrg')
        self.assertNotContains(res, 'dir_comp_1_private@example.com')

        # Page 2 and junk page numbers are safe
        res_p2 = self.client.get(f'{dir_url}?page=2')
        self.assertEqual(res_p2.status_code, 200)
        self.assertEqual(len(res_p2.context['profiles']), 1)

        for junk in ('notanumber', '9999', '-3', ''):
            res_junk = self.client.get(f'{dir_url}?page={junk}')
            self.assertEqual(res_junk.status_code, 200)

        # Type filter & unknown type ignored
        res_prof = self.client.get(f'{dir_url}?type=professor')
        self.assertEqual(res_prof.status_code, 200)
        self.assertEqual(len(res_prof.context['profiles']), 1)
        self.assertIn('<script>', res_prof.context['profiles'][0].display_name)
        html_prof = res_prof.content.decode('utf-8')
        self.assertNotIn('<script>alert("name_xss")</script>', html_prof)
        self.assertIn('&lt;script&gt;alert(&quot;name_xss&quot;)&lt;/script&gt;', html_prof)
        self.assertIn('rel="noopener noreferrer nofollow ugc"', html_prof)
        self.assertNotIn(prof_u.email, html_prof)

        res_unknown = self.client.get(f'{dir_url}?type=hacker')
        self.assertEqual(res_unknown.status_code, 200)
        self.assertEqual(res_unknown.context['selected_type'], '')
        self.assertEqual(res_unknown.context['page_obj'].paginator.count, 13)

        # Search query matching headline & skill produces distinct results (no duplicates)
        res_q = self.client.get(f'{dir_url}?q=Python')
        self.assertEqual(res_q.status_code, 200)
        matched_ids = [p.pk for p in res_q.context['profiles']]
        self.assertEqual(len(matched_ids), 2)
        self.assertEqual(len(matched_ids), len(set(matched_ids)))

    def test_detail_view_public_vs_404_and_no_email_or_xss(self):
        u1 = self._make_user('det_pub')
        p_pub = self._make_profile(
            u1,
            display_name='Public Partner',
            about='<script>bad()</script>',
            status=CollaboratorProfile.STATUS_APPROVED,
            is_public=True,
        )
        res = self.client.get(reverse('collaborators:detail', kwargs={'slug': p_pub.slug}))
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertNotIn('<script>bad()</script>', html)
        self.assertIn('&lt;script&gt;bad()&lt;/script&gt;', html)
        self.assertIn('rel="noopener noreferrer nofollow ugc"', html)
        self.assertNotIn(u1.email, html)

        # Non-public profiles return 404
        for idx, (st, pub) in enumerate([
            (CollaboratorProfile.STATUS_PENDING, True),
            (CollaboratorProfile.STATUS_REJECTED, True),
            (CollaboratorProfile.STATUS_APPROVED, False),
        ]):
            u = self._make_user(f'det_nonpub_{idx}')
            p = self._make_profile(u, status=st, is_public=pub)
            self.assertEqual(
                self.client.get(reverse('collaborators:detail', kwargs={'slug': p.slug})).status_code,
                404,
            )

        self.assertEqual(
            self.client.get(reverse('collaborators:detail', kwargs={'slug': 'does-not-exist-123'})).status_code,
            404,
        )

    def test_apply_validation_security_and_single_profile_per_user(self):
        apply_url = reverse('collaborators:apply')
        self.assertEqual(self.client.get(apply_url).status_code, 302)

        user = self._make_user('applicant_1')
        self.client.force_login(user)

        # Reject dangerous URL schemes
        for bad_url in ('javascript:alert(1)', 'ftp://example.com/file', 'data:text/html,<script>alert(1)</script>'):
            res = self.client.post(apply_url, {
                'collaborator_type': CollaboratorProfile.TYPE_COMPANY,
                'organization': 'Test Org',
                'display_name': 'Test Team',
                'headline': 'Helping students',
                'website': bad_url,
            })
            self.assertEqual(res.status_code, 200, f'Expected validation error for {bad_url}')
            self.assertFalse(CollaboratorProfile.objects.filter(user=user).exists())

        # Reject more than 12 focus skills
        res_13 = self.client.post(apply_url, {
            'collaborator_type': CollaboratorProfile.TYPE_COMPANY,
            'organization': 'Test Org',
            'display_name': 'Test Team',
            'headline': 'Helping students',
            'focus_skills': [s.pk for s in self.skills[:13]],
        })
        self.assertEqual(res_13.status_code, 200)
        self.assertFalse(CollaboratorProfile.objects.filter(user=user).exists())

        # Valid submission creates PENDING and ignores forged status/slug/approved_at
        res_ok = self.client.post(apply_url, {
            'collaborator_type': CollaboratorProfile.TYPE_PROFESSOR,
            'organization': 'Good University',
            'display_name': 'Prof Good',
            'headline': 'Mentoring ML projects',
            'website': 'https://good.edu',
            'focus_skills': [s.pk for s in self.skills[:12]],
            'status': CollaboratorProfile.STATUS_APPROVED,
            'slug': 'forged-slug',
            'approved_at': '2020-01-01T00:00:00Z',
        })
        self.assertRedirects(res_ok, reverse('collaborators:workspace'))
        profile = CollaboratorProfile.objects.get(user=user)
        self.assertEqual(profile.status, CollaboratorProfile.STATUS_PENDING)
        self.assertNotEqual(profile.slug, 'forged-slug')
        self.assertIsNone(profile.approved_at)
        self.assertEqual(profile.focus_skills.count(), 12)

        # Second GET/POST to apply redirects to workspace
        self.assertRedirects(self.client.get(apply_url), reverse('collaborators:workspace'))
        self.assertRedirects(self.client.post(apply_url, {'organization': 'Other'}), reverse('collaborators:workspace'))

    def test_apply_handles_integrity_error_on_double_submit(self):
        user = self._make_user('double_sub')
        self.client.force_login(user)

        with patch.object(CollaboratorProfile, 'save', side_effect=IntegrityError('duplicate')):
            res = self.client.post(reverse('collaborators:apply'), {
                'collaborator_type': CollaboratorProfile.TYPE_COMPANY,
                'organization': 'Race Org',
                'display_name': 'Race Team',
                'headline': 'Concurrency test',
            })
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.url, reverse('collaborators:workspace'))

    def test_workspace_edit_owner_only_and_rejected_resubmission(self):
        workspace_url = reverse('collaborators:workspace')
        edit_url = reverse('collaborators:edit')

        # Anonymous denied
        self.assertEqual(self.client.get(workspace_url).status_code, 302)
        self.assertEqual(self.client.get(edit_url).status_code, 302)

        # User without profile redirected to apply
        no_prof_user = self._make_user('no_prof')
        self.client.force_login(no_prof_user)
        self.assertRedirects(self.client.get(workspace_url), reverse('collaborators:apply'))
        self.assertRedirects(self.client.get(edit_url), reverse('collaborators:apply'))

        # Owner with rejected profile edits -> becomes pending; org/type/status unchanged by POST
        owner = self._make_user('owner_u')
        profile = self._make_profile(
            owner,
            collab_type=CollaboratorProfile.TYPE_COMPANY,
            organization='Original Corp',
            status=CollaboratorProfile.STATUS_REJECTED,
        )
        other_user = self._make_user('other_u')
        other_profile = self._make_profile(
            other_user,
            organization='Other Corp',
            status=CollaboratorProfile.STATUS_APPROVED,
        )

        self.client.force_login(owner)
        ws_res = self.client.get(workspace_url)
        self.assertEqual(ws_res.status_code, 200)
        self.assertContains(ws_res, 'Application rejected')
        self.assertNotContains(ws_res, owner.email)

        edit_res = self.client.post(edit_url, {
            'display_name': 'Updated Display',
            'headline': 'Updated Headline',
            'about': 'Updated bio',
            'website': 'https://updated.example.com',
            'location': 'NYC',
            'is_public': True,
            'collaborator_type': CollaboratorProfile.TYPE_PROFESSOR,
            'organization': 'Hijacked Org',
            'status': CollaboratorProfile.STATUS_APPROVED,
        })
        self.assertRedirects(edit_res, workspace_url)
        profile.refresh_from_db()
        other_profile.refresh_from_db()

        self.assertEqual(profile.display_name, 'Updated Display')
        self.assertEqual(profile.collaborator_type, CollaboratorProfile.TYPE_COMPANY)
        self.assertEqual(profile.organization, 'Original Corp')
        self.assertEqual(profile.status, CollaboratorProfile.STATUS_PENDING)
        self.assertEqual(other_profile.organization, 'Other Corp')

    def test_withdraw_is_post_only_and_reverts_role(self):
        withdraw_url = reverse('collaborators:withdraw')
        self.assertEqual(self.client.post(withdraw_url).status_code, 302)

        user = self._make_user('withdraw_u')
        profile = self._make_profile(user, collab_type=CollaboratorProfile.TYPE_COMPANY, organization='Gone Inc')
        approve_profile(profile)
        user.role_profile.refresh_from_db()
        self.assertEqual(user.role_profile.role, UserRole.COMPANY)
        self.assertTrue(user.role_profile.is_verified)

        self.client.force_login(user)
        self.assertEqual(self.client.get(withdraw_url).status_code, 405)
        self.assertTrue(CollaboratorProfile.objects.filter(pk=profile.pk).exists())

        res = self.client.post(withdraw_url)
        self.assertRedirects(res, reverse('collaborators:directory'))
        self.assertFalse(CollaboratorProfile.objects.filter(pk=profile.pk).exists())
        user.role_profile.refresh_from_db()
        self.assertEqual(user.role_profile.role, UserRole.STUDENT)
        self.assertFalse(user.role_profile.is_verified)

    def test_admin_actions_and_save_model_sync_roles(self):
        ma = CollaboratorProfileAdmin(CollaboratorProfile, AdminSite())
        req = self.factory.post('/admin/collaborators/collaboratorprofile/')
        req.user = self.admin_user

        u1 = self._make_user('adm_act_1')
        p1 = self._make_profile(u1, collab_type=CollaboratorProfile.TYPE_PROFESSOR, organization='Action Univ')

        # Admin actions
        approve_profiles(ma, req, CollaboratorProfile.objects.filter(pk=p1.pk))
        p1.refresh_from_db()
        u1.role_profile.refresh_from_db()
        self.assertEqual(p1.status, CollaboratorProfile.STATUS_APPROVED)
        self.assertEqual(u1.role_profile.role, UserRole.PROFESSOR)
        self.assertTrue(u1.role_profile.is_verified)

        reject_profiles(ma, req, CollaboratorProfile.objects.filter(pk=p1.pk))
        p1.refresh_from_db()
        u1.role_profile.refresh_from_db()
        self.assertEqual(p1.status, CollaboratorProfile.STATUS_REJECTED)
        self.assertEqual(u1.role_profile.role, UserRole.STUDENT)
        self.assertFalse(u1.role_profile.is_verified)

        # Admin save_model syncs role when status changes in form
        u2 = self._make_user('adm_save_2')
        p2 = self._make_profile(u2, collab_type=CollaboratorProfile.TYPE_COMPANY, organization='SaveModel Co')
        form_class = ma.get_form(req, p2)
        form = form_class({
            'user': u2.pk,
            'collaborator_type': CollaboratorProfile.TYPE_COMPANY,
            'organization': 'SaveModel Co',
            'display_name': p2.display_name,
            'headline': p2.headline,
            'about': '',
            'website': 'https://example.com',
            'location': 'Remote',
            'status': CollaboratorProfile.STATUS_APPROVED,
            'is_public': True,
        }, instance=p2)
        self.assertTrue(form.is_valid(), form.errors)
        obj = form.save(commit=False)
        ma.save_model(req, obj, form, change=True)

        p2.refresh_from_db()
        u2.role_profile.refresh_from_db()
        self.assertEqual(p2.status, CollaboratorProfile.STATUS_APPROVED)
        self.assertIsNotNone(p2.approved_at)
        self.assertEqual(u2.role_profile.role, UserRole.COMPANY)
        self.assertTrue(u2.role_profile.is_verified)

        # Rejecting via save_model reverts role
        form_rej = form_class({
            'user': u2.pk,
            'collaborator_type': CollaboratorProfile.TYPE_COMPANY,
            'organization': 'SaveModel Co',
            'display_name': p2.display_name,
            'headline': p2.headline,
            'about': '',
            'website': 'https://example.com',
            'location': 'Remote',
            'status': CollaboratorProfile.STATUS_REJECTED,
            'is_public': True,
        }, instance=p2)
        self.assertTrue(form_rej.is_valid(), form_rej.errors)
        obj_rej = form_rej.save(commit=False)
        ma.save_model(req, obj_rej, form_rej, change=True)

        u2.role_profile.refresh_from_db()
        self.assertEqual(u2.role_profile.role, UserRole.STUDENT)
        self.assertFalse(u2.role_profile.is_verified)
