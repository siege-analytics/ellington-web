"""Backing track: render attaches to the session, audio is served signed-in."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.audio.tasks import render_backing
from apps.charts.models import ChordEvent, Measure, Section, Song, Songbook
from apps.practice.models import BackingTrack, PracticeSession, Recording
from apps.styles.models import StylePreset

User = get_user_model()
MEDIA = tempfile.mkdtemp(prefix="backing-test-")


def _fake_mscore(cmd, **kwargs):
    Path(cmd[2]).write_bytes(b"0123456789")
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


@override_settings(MEDIA_ROOT=MEDIA)
class BackingTrackFlowTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user(username="player")
        self.other = User.objects.create_user(username="stranger")
        book = Songbook.objects.create(slug="bk", title="Bk")
        self.song = Song.objects.create(slug="s", title="S", songbook=book, key="C#")
        section = Section.objects.create(song=self.song, label="A", order_index=0)
        measure = Measure.objects.create(section=section, number_in_section=1)
        ChordEvent.objects.create(
            measure=measure, beat=Decimal("1"), chord_symbol="Bb7",
        )
        preset = StylePreset.objects.create(slug="p", display_name="P")
        self.session = PracticeSession.objects.create(
            user=self.user, song=self.song, target_preset=preset, tempo_bpm=100,
        )
        self.detail = reverse("practice:session_detail", args=[self.session.pk])
        self.audio = reverse("practice:session_backing_audio", args=[self.session.pk])

    def _render(self):
        with mock.patch("apps.audio.tasks.subprocess.run", side_effect=_fake_mscore):
            return render_backing(
                self.song.pk, tempo_bpm=100, key="C#", session_id=self.session.pk,
            )

    def test_button_queues_a_render_for_this_session(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(self.detail), "Make backing track")
        with mock.patch("apps.audio.tasks.render_backing.delay") as delay:
            self.client.post(
                reverse("practice:session_make_backing", args=[self.session.pk])
            )
        self.assertEqual(delay.call_args.kwargs["session_id"], self.session.pk)

    def test_render_attaches_and_page_plays_it(self):
        pk = self._render()
        self.session.refresh_from_db()
        self.assertEqual(self.session.backing_track_id, pk)
        self.assertIsNone(BackingTrack.objects.get(pk=pk).bank)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(self.detail), self.audio)
        full = self.client.get(self.audio)
        self.assertEqual(b"".join(full.streaming_content), b"0123456789")
        part = self.client.get(self.audio, HTTP_RANGE="bytes=2-4")
        self.assertEqual((part.status_code, part.content), (206, b"234"))
        self.assertEqual(part["Content-Range"], "bytes 2-4/10")

    def test_changed_song_is_rendered_again(self):
        self._render()
        self.song.save()
        with mock.patch("apps.audio.tasks.subprocess.run", side_effect=_fake_mscore) as run:
            render_backing(self.song.pk, tempo_bpm=100, key="C#")
        run.assert_called_once()

    def test_audio_is_private(self):
        self._render()
        recording = Recording.objects.create(session=self.session, file_ref="x.wav")
        rec_url = reverse("practice:recording_audio", args=[recording.pk])
        for url in (self.audio, rec_url):
            self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.other)
        for url in (self.audio, rec_url):
            self.assertEqual(self.client.get(url).status_code, 404)
