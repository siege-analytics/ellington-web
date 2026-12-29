"""Songbooks from PDF uploads are private until the uploader shares them."""

import importlib

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from apps.practice.forms import PracticeSessionForm

from .models import ChartImport, Song, Songbook, SongbookShare
from .permissions import can_access_song, visible_songs

User = get_user_model()
migration = importlib.import_module(
    "apps.charts.migrations.0006_private_uploaded_songbooks"
)


class PrivateUploadTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("uploader", password="x")
        self.other = User.objects.create_user("other", password="x")
        self.book = Songbook.objects.create(
            slug="mine", title="Mine", owner=self.owner, visibility="private",
        )
        self.run = ChartImport.objects.create(
            user=self.owner, file_ref="pdf_upload/a.pdf", source_songbook=self.book,
        )
        self.song = Song.objects.create(
            slug="mine-tune", title="Scanned Tune", songbook=self.book,
            import_run=self.run,
        )
        seed = Songbook.objects.create(slug="seed", title="Seed")
        self.seed_song = Song.objects.create(slug="seed-tune", title="Seed Tune", songbook=seed)
        self.upload_in_seed = Song.objects.create(
            slug="seed-upload", title="Upload In Seed", songbook=seed, import_run=self.run,
        )

    def test_owner_sees_everything_and_others_only_seed_songs(self):
        self.assertEqual(visible_songs(self.owner).count(), 3)
        self.assertEqual(list(visible_songs(self.other)), [self.seed_song])

    def test_share_or_publish_opens_it(self):
        SongbookShare.objects.create(songbook=self.book, sharer=self.owner, recipient=self.other)
        self.assertTrue(can_access_song(self.other, self.song))
        SongbookShare.objects.all().delete()
        self.assertFalse(can_access_song(self.other, self.song))
        self.book.visibility = "public"
        self.book.save()
        self.assertTrue(can_access_song(self.other, self.song))

    def test_session_form_offers_and_accepts_only_visible_songs(self):
        form = PracticeSessionForm(user=self.other, data={"song": self.song.pk})
        self.assertNotIn(self.song, form.fields["song"].queryset)
        self.assertIn("song", form.errors)

    @override_settings(ROOT_URLCONF="ellington_web.urls")
    def test_routes_refuse_other_users(self):
        self.client.force_login(self.other, backend="django.contrib.auth.backends.ModelBackend")
        self.assertEqual(self.client.get(f"/charts/songs/{self.song.pk}/fires/").status_code, 404)
        response = self.client.post(
            "/charts/comments/add/", {"song_id": self.song.pk, "body": "hi"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(self.client.get("/charts/songbooks/"), "Mine")
        self.assertNotContains(self.client.get("/practice/sessions/new/"), "mine-tune")

    def test_migration_privatises_uploaded_books(self):
        self.book.visibility = "public"
        self.book.save()
        old = Songbook.objects.create(slug="old", title="Old")
        run = ChartImport.objects.create(
            user=self.owner, file_ref="pdf_upload/b.pdf", source_songbook=old,
        )
        Song.objects.create(slug="old-tune", title="Old Tune", songbook=old, import_run=run)
        migration.make_private(django_apps, None)
        self.book.refresh_from_db()
        old.refresh_from_db()
        self.assertEqual(self.book.visibility, "private")
        self.assertEqual((old.visibility, old.owner), ("private", self.owner))
        self.assertEqual(Songbook.objects.get(slug="seed").visibility, "public")
