from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserRole
from analysis.models import SkillAnalysis, SkillGap
from jobs.models import JobRole
from skills.models import Skill

from . import integrations, matching
from .models import Resource, ResourceProgress, ResourceReport, TargetRole

User = get_user_model()


def make_user(name, staff=False):
    return User.objects.create_user(username=name, password="pass12345", is_staff=staff)


class ResourceTests(TestCase):
    def setUp(self):
        self.student = make_user("stu")
        self.other = make_user("other")
        self.collab = make_user("collab", staff=True)  # staff count as collaborators
        self.django = Skill.objects.create(name="Django")
        self.sql = Skill.objects.create(name="SQL")
        self.approved = self.make("Django for beginners", "https://example.com/django", [self.django])
        self.approved.status = Resource.Status.APPROVED
        self.approved.save()
        self.pending = self.make("Hidden draft", "https://example.com/hidden", [self.sql])

    def make(self, title, url, skills, level="beginner"):
        res = Resource.objects.create(
            provider=self.collab, provider_name="Acme", title=title, url=url,
            description="A long enough description for the resource.", level=level,
        )
        res.skills.set(skills)
        return res

    def login(self, user):
        self.client.login(username=user.username, password="pass12345")

    # ---- visibility ----
    def test_login_needed(self):
        self.assertEqual(self.client.get(reverse("resources:library")).status_code, 302)

    def test_library_shows_only_approved(self):
        self.login(self.student)
        response = self.client.get(reverse("resources:library"))
        self.assertContains(response, "Django for beginners")
        self.assertNotContains(response, "Hidden draft")

    def test_pending_hidden_from_students_visible_to_provider(self):
        self.login(self.student)
        self.assertEqual(self.client.get(self.pending.get_absolute_url()).status_code, 404)
        self.login(self.collab)
        self.assertEqual(self.client.get(self.pending.get_absolute_url()).status_code, 200)

    # ---- collaborators ----
    def test_student_cannot_share(self):
        self.login(self.student)
        self.assertEqual(self.client.get(reverse("resources:create")).status_code, 403)

    def valid_data(self, **extra):
        data = {
            "title": "SQL basics", "resource_type": "course", "level": "beginner",
            "description": "Learn SQL step by step with free exercises.",
            "url": "https://example.com/sql", "skills": [self.sql.pk],
            "roles_text": "Data Analyst, data analyst, backend developer", "provider_name": "Acme",
        }
        data.update(extra)
        return data

    def test_collaborator_share_goes_to_pending_with_clean_roles(self):
        self.login(self.collab)
        self.client.post(reverse("resources:create"), self.valid_data())
        res = Resource.objects.get(title="SQL basics")
        self.assertEqual(res.status, Resource.Status.PENDING)
        self.assertEqual(res.provider, self.collab)
        self.assertEqual(sorted(r.name for r in res.roles.all()), ["backend developer", "data analyst"])

    def test_bad_links_are_refused(self):
        self.login(self.collab)
        for bad in ("javascript:alert(1)", "ftp://example.com/file", "not a link"):
            response = self.client.post(reverse("resources:create"), self.valid_data(url=bad))
            self.assertEqual(response.status_code, 200, bad)
        self.assertFalse(Resource.objects.filter(title="SQL basics").exists())

    def test_duplicate_link_refused(self):
        self.login(self.collab)
        self.client.post(reverse("resources:create"), self.valid_data(url="https://example.com/django"))
        self.assertFalse(Resource.objects.filter(title="SQL basics").exists())

    def test_edit_sends_back_to_review(self):
        self.login(self.collab)
        data = self.valid_data(title="Django for beginners", url="https://example.com/django", skills=[self.django.pk])
        self.client.post(reverse("resources:update", args=[self.approved.slug]), data)
        self.approved.refresh_from_db()
        self.assertEqual(self.approved.status, Resource.Status.PENDING)

    def test_only_owner_can_edit(self):
        staff2 = make_user("collab2", staff=True)
        self.login(staff2)
        self.assertEqual(self.client.get(reverse("resources:update", args=[self.approved.slug])).status_code, 404)

    # ---- student actions ----
    def test_open_counts_and_redirects_post_only(self):
        self.login(self.student)
        url = reverse("resources:open", args=[self.approved.slug])
        self.assertEqual(self.client.get(url).status_code, 405)
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "https://example.com/django")
        self.approved.refresh_from_db()
        self.assertEqual(self.approved.open_count, 1)
        self.assertEqual(ResourceProgress.objects.get().state, "in_progress")

    def test_cannot_open_unapproved(self):
        self.login(self.student)
        self.assertEqual(self.client.post(reverse("resources:open", args=[self.pending.slug])).status_code, 404)

    def test_progress_set_and_remove(self):
        self.login(self.student)
        url = reverse("resources:progress", args=[self.approved.slug])
        self.client.post(url, {"state": "completed"})
        self.assertEqual(ResourceProgress.objects.get().state, "completed")
        self.client.post(url, {"state": "remove"})
        self.assertFalse(ResourceProgress.objects.exists())
        self.client.post(url, {"state": "nonsense"})
        self.assertFalse(ResourceProgress.objects.exists())

    def test_report_once(self):
        self.login(self.student)
        url = reverse("resources:report", args=[self.approved.slug])
        self.client.post(url, {"reason": "Link is broken"})
        self.client.post(url, {"reason": "Link is broken again"})
        self.assertEqual(ResourceReport.objects.count(), 1)

    # ---- matching ----
    def ctx(self, **kw):
        base = dict(has_profile=True, owned_skill_ids=set(), gap_skill_ids=set(), roles=[], level="")
        base.update(kw)
        return integrations.StudentContext(**base)

    def test_gap_skill_ranks_first_with_reason(self):
        extra = self.make("Advanced SQL", "https://example.com/sql2", [self.sql])
        extra.status = Resource.Status.APPROVED
        extra.save()
        with patch("resources.matching.integrations.get_student_context",
                   return_value=self.ctx(gap_skill_ids={self.sql.pk}, roles=["Data Analyst"])):
            items, personalised = matching.recommend(self.student)
        self.assertTrue(personalised)
        self.assertEqual(items[0].title, "Advanced SQL")
        self.assertIn("SQL", items[0].reasons[0])
        self.assertNotIn(self.approved, items)  # Django is not a gap, so it scores 0

    def test_role_match_scores(self):
        role = TargetRole.objects.create(name="backend developer")
        self.approved.roles.add(role)
        with patch("resources.matching.integrations.get_student_context",
                   return_value=self.ctx(roles=["Backend Developer"])):
            items, personalised = matching.recommend(self.student)
        self.assertTrue(personalised)
        self.assertIn("job preference", items[0].reasons[0])

    def test_completed_resources_are_left_out(self):
        ResourceProgress.objects.create(user=self.student, resource=self.approved, state="completed")
        with patch("resources.matching.integrations.get_student_context",
                   return_value=self.ctx(gap_skill_ids={self.django.pk})):
            items, _ = matching.recommend(self.student)
        self.assertEqual(items, [])

    def test_new_student_gets_newest_resources(self):
        items, personalised = matching.recommend(self.student)
        self.assertFalse(personalised)
        self.assertEqual([i.title for i in items], ["Django for beginners"])

    def test_pages_load_for_student_without_profile(self):
        self.login(self.student)
        for name in ("recommended", "library", "my_learning"):
            self.assertEqual(self.client.get(reverse(f"resources:{name}")).status_code, 200, name)

    def test_recommendations_use_latest_role_check_and_declared_skills(self):
        self.student.declared_skills.create(skill=self.django, level="intermediate")
        role = JobRole.objects.create(title="Backend developer")
        analysis = SkillAnalysis.objects.create(student=self.student, job_role=role)
        SkillGap.objects.create(
            analysis=analysis, skill=self.sql, status="missing", priority="high",
            required_level="Advanced",
        )

        context = integrations.get_student_context(self.student)

        self.assertEqual(context.roles, ["Backend developer"])
        self.assertEqual(context.gap_skill_ids, {self.sql.pk})
        self.assertEqual(context.owned_skill_ids, {self.django.pk})
        self.assertEqual(context.level, "advanced")

    def test_verified_company_role_can_share_resources(self):
        UserRole.objects.create(user=self.other, role=UserRole.COMPANY, is_verified=True)
        self.assertTrue(integrations.is_collaborator(self.other))