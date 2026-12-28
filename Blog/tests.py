from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from . import analytics
from .models import Comment, Post

User = get_user_model()


class BlogTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user(username="alice", password="pass12345")
        self.bob = User.objects.create_user(username="bob", password="pass12345")
        self.post = Post.objects.create(
            author=self.alice, title="My internship story", post_type="experience", body="It went well."
        )
        self.draft = Post.objects.create(
            author=self.alice, title="Sec`ret draft", body="Not ready.", status=Post.Status.DRAFT
        )

    def login(self, user):
        self.client.login(username=user.username, password="pass12345")

    def test_list_shows_only_published(self):
        response = self.client.get(reverse("blog:post_list"))
        self.assertContains(response, "My internship story")
        self.assertNotContains(response, "Secret draft")

    def test_author_pages_render(self):
        self.login(self.alice)
        urls = [
            reverse("blog:post_create"),
            reverse("blog:post_update", args=[self.post.slug]),
            reverse("blog:post_delete", args=[self.post.slug]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_job_analytics_page_renders(self):
        self.login(self.bob)
        self.assertEqual(self.client.get(reverse("blog:job_analytics")).status_code, 200)

    def test_draft_is_private(self):
        self.login(self.bob)
        self.assertEqual(self.client.get(self.draft.get_absolute_url()).status_code, 404)
        self.login(self.alice)
        self.assertEqual(self.client.get(self.draft.get_absolute_url()).status_code, 200)

    def test_login_needed_to_write(self):
        response = self.client.post(reverse("blog:post_create"), {"title": "x", "body": "y"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Post.objects.count(), 2)

    def test_only_author_can_edit_or_delete(self):
        self.login(self.bob)
        self.assertEqual(self.client.get(reverse("blog:post_update", args=[self.post.slug])).status_code, 403)
        self.assertEqual(self.client.post(reverse("blog:post_delete", args=[self.post.slug])).status_code, 403)
        self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())

    def test_student_cannot_post_opportunity(self):
        self.login(self.bob)
        data = {"title": "Fake job", "post_type": "opportunity", "body": "Apply now", "company_name": "X", "status": "published"}
        response = self.client.post(reverse("blog:post_create"), data)
        self.assertEqual(response.status_code, 200)  # form shown again with an error
        self.assertFalse(Post.objects.filter(title="Fake job").exists())

    def test_collaborator_can_post_opportunity_with_tags(self):
        self.bob.is_staff = True  # staff count as collaborators
        self.bob.save()
        self.login(self.bob)
        data = {
            "title": "Python intern", "post_type": "opportunity", "body": "Join us.",
            "company_name": "Acme", "status": "published", "tags_text": "Python, internship, python",
        }
        self.client.post(reverse("blog:post_create"), data)
        post = Post.objects.get(title="Python intern")
        self.assertEqual(sorted(t.name for t in post.tags.all()), ["internship", "python"])

    def test_like_toggle(self):
        self.login(self.bob)
        url = reverse("blog:toggle_like", args=[self.post.slug])
        self.client.post(url)
        self.assertEqual(self.post.likes.count(), 1)
        self.client.post(url)
        self.assertEqual(self.post.likes.count(), 0)

    def test_like_needs_post_not_get(self):
        self.login(self.bob)
        self.assertEqual(self.client.get(reverse("blog:toggle_like", args=[self.post.slug])).status_code, 405)

    def test_replies_stay_one_level_deep(self):
        self.login(self.bob)
        url = reverse("blog:add_comment", args=[self.post.slug])
        self.client.post(url, {"body": "first"})
        first = Comment.objects.get(body="first")
        self.client.post(url, {"body": "second", "parent": first.pk})
        second = Comment.objects.get(body="second")
        self.client.post(url, {"body": "third", "parent": second.pk})
        self.assertEqual(Comment.objects.get(body="third").parent, first)

    def test_unsafe_next_url_is_ignored(self):
        self.login(self.bob)
        response = self.client.post(
            reverse("blog:toggle_like", args=[self.post.slug]), {"next": "https://evil.example/"}
        )
        self.assertEqual(response.url, self.post.get_absolute_url())

    def test_html_in_post_is_escaped(self):
        Post.objects.create(author=self.alice, title="Xss", body="<script>alert(1)</script>")
        response = self.client.get(Post.objects.get(title="Xss").get_absolute_url())
        self.assertNotContains(response, "<script>alert(1)</script>")

    def test_clean_query_string_drops_unknown_keys(self):
        cleaned = analytics.clean_query_string("keyword=python&evil=1&skills=3&skills=4&period=")
        self.assertIn("keyword=python", cleaned)
        self.assertIn("skills=3", cleaned)
        self.assertNotIn("evil", cleaned)
        self.assertNotIn("period", cleaned)