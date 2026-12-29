"""The front page and the links it and the shared nav offer."""

from __future__ import annotations

import re
import secrets

from django.contrib.auth import get_user_model
from django.test import TestCase

User = get_user_model()


class FrontPageTests(TestCase):
    def test_root_is_the_ellington_front_page(self):
        response = self.client.get("/")
        self.assertContains(response, 'id="ellington-nav"')
        self.assertContains(response, "companion for jazz guitar")
        self.assertNotContains(response, "Welcome to your new Wagtail site")

    def test_every_link_on_it_works_when_signed_in(self):
        user = User.objects.create_user(
            username="visitor", password=secrets.token_urlsafe(16),
        )
        self.client.force_login(user)
        html = self.client.get("/").content.decode()
        links = set(re.findall(r'href="(/[^"]*)"', html))
        links = {u for u in links if not u.startswith("/static/")}
        self.assertIn("/voicings/", links)
        for url in links:
            self.assertEqual(self.client.get(url).status_code, 200, url)
