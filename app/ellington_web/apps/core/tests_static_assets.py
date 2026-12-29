"""Every static file a template or the stylesheet names must be collectable."""

from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase

PROJECT = Path(settings.BASE_DIR).parent


class StaticAssetTests(SimpleTestCase):
    def test_template_references_are_found(self):
        names = set()
        for template in PROJECT.rglob("*.html"):
            names |= set(
                re.findall(r"{% static ['\"]([^'\"]+)['\"]", template.read_text())
            )
        self.assertIn("css/brand.css", names)
        for name in sorted(names):
            self.assertIsNotNone(finders.find(name), name)

    def test_stylesheet_urls_are_found(self):
        css = Path(finders.find("css/brand.css"))
        for url in re.findall(r"url\(['\"]?([^'\")]+)", css.read_text()):
            if url.startswith(("data:", "http")):
                continue
            path = url.split("?")[0].split("#")[0]
            target = (
                PROJECT / path.lstrip("/") if path.startswith("/static/")
                else css.parent / path
            )
            self.assertTrue(target.is_file(), url)
