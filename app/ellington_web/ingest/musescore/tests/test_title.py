"""Title extraction: work title, movement title, or neither."""

from __future__ import annotations

from types import SimpleNamespace

from django.test import SimpleTestCase

from ingest.musescore.parser import _title_from


class TitleFromMetadataTests(SimpleTestCase):
    def test_work_title_wins(self):
        meta = SimpleNamespace(title="Work", movementName="Movement")
        self.assertEqual(_title_from(meta), "Work")

    def test_movement_title_is_used(self):
        meta = SimpleNamespace(title=None, movementName="My Tune")
        self.assertEqual(_title_from(meta), "My Tune")

    def test_file_name_is_not_a_title(self):
        meta = SimpleNamespace(title=None, movementName="ellington-mscore-ab12.musicxml")
        self.assertEqual(_title_from(meta), "(untitled)")
