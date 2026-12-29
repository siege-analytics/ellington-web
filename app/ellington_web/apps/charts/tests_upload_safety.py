"""PDF uploads must not crash or overwrite other songs."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.charts.forms import PDFUploadForm, _songbooks_to_add_to
from apps.charts.models import ChartImport, Song, Songbook
from apps.charts.omr import OmrOutcome
from apps.charts.tasks import _ingest_outcome
from ingest.musescore.parser import ParsedSong

User = get_user_model()


def _untitled():
    return ParsedSong(
        title="(untitled)", composer="", style="", key="C",
        time_signature="4/4", tempo_bpm=None, sections=[], warnings=[],
    )


class UploadSafetyTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user(username="alice")
        self.bob = User.objects.create_user(username="bob")
        self.book = Songbook.objects.create(slug="b", title="B", owner=self.alice)

    def _ingest(self, ref):
        ci = ChartImport.objects.create(
            user=self.alice, file_ref=ref, source_songbook=self.book,
        )
        with mock.patch(
            "ingest.musescore.parser.parse_path", return_value=[_untitled()],
        ), mock.patch("apps.charts.tasks._cleanup_workspace"):
            _ingest_outcome(ci, OmrOutcome(mscz_path=Path("x.mscz")))
        return ci

    def test_two_untitled_uploads_stay_two_songs(self):
        first, second = self._ingest("a.pdf"), self._ingest("b.pdf")
        self.assertEqual(
            sorted(Song.objects.values_list("title", flat=True)),
            sorted(f"Untitled chart (import #{c.pk})" for c in (first, second)),
        )

    def test_only_own_books_are_offered(self):
        self.assertIn(self.book, _songbooks_to_add_to(self.alice))
        self.assertNotIn(self.book, _songbooks_to_add_to(self.bob))
        form = PDFUploadForm({"songbook": self.book.pk}, user=self.bob)
        self.assertIn("songbook", form.errors)

    def test_older_ownerless_book_stays_available_to_its_uploader(self):
        old = Songbook.objects.create(slug="old", title="Old")
        ChartImport.objects.create(
            user=self.alice, file_ref="o.pdf", source_songbook=old,
        )
        self.assertIn(old, _songbooks_to_add_to(self.alice))
        self.assertNotIn(old, _songbooks_to_add_to(self.bob))
