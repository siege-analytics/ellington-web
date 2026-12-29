"""DEBUG parsing, and what is and is not reachable under /media/ and /static/."""

import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase, override_settings

from ellington_web.env import env_flag, secret_key

MEDIA = tempfile.mkdtemp(prefix="media-route-test-")


class EnvFlagTests(SimpleTestCase):
    def test_only_explicit_yes_is_on(self):
        for value, expected in [
            ("0", False), ("false", False), ("", False), ("no", False),
            ("1", True), ("true", True), ("TRUE", True), (" on ", True),
        ]:
            with mock.patch.dict(os.environ, {"DEBUG": value}):
                self.assertIs(env_flag("DEBUG"), expected, repr(value))

    def test_unset_is_off(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIs(env_flag("DEBUG"), False)


class SecretKeyTests(SimpleTestCase):
    def test_required_when_debug_is_off(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ImproperlyConfigured):
                secret_key(False)
            self.assertTrue(secret_key(True))
        with mock.patch.dict(os.environ, {"SECRET_KEY": "abc"}):
            self.assertEqual(secret_key(False), "abc")


@override_settings(MEDIA_ROOT=MEDIA, ROOT_URLCONF="ellington_web.urls")
class MediaRouteTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for rel in ["recordings/a.wav", "backings/b.mp3", "pdf_upload/c.pdf",
                    "images/hero.png", "original_images/hero.png"]:
            path = Path(MEDIA) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"data")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def _status(self, url):
        response = self.client.get(url)
        if response.streaming:
            b"".join(response.streaming_content)
        return response.status_code

    def test_user_files_are_not_served_by_path(self):
        for url in ["/media/recordings/a.wav", "/media/backings/b.mp3",
                    "/media/pdf_upload/c.pdf", "/media/images/../recordings/a.wav",
                    "/media/images/%2e%2e/recordings/a.wav"]:
            # 400 is Django refusing a path that climbs out of the folder.
            self.assertIn(self._status(url), (400, 404), url)

    def test_cms_renditions_are_public_and_originals_are_staff_only(self):
        self.assertEqual(self._status("/media/images/hero.png"), 200)
        self.assertEqual(self._status("/media/original_images/hero.png"), 404)
        staff = get_user_model().objects.create_user("editor", password="x", is_staff=True)
        self.client.force_login(staff, backend=settings.AUTHENTICATION_BACKENDS[-1])
        self.assertEqual(self._status("/media/original_images/hero.png"), 200)
