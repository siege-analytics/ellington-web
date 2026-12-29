"""A placeholder analysis run must not read as feedback on the take (#291)."""

from __future__ import annotations

from django.test import TestCase
from django.urls import reverse

from apps.practice.models import AnalysisStatus, Recording
from apps.practice.tests_analysis import _build_recording, _build_song_with_progression


class NoFakeFeedbackTests(TestCase):
    def test_completed_placeholder_run_is_not_shown_as_analysis(self):
        recording = _build_recording(_build_song_with_progression())
        Recording.objects.filter(pk=recording.pk).update(
            analysis_status=AnalysisStatus.COMPLETE,
        )
        self.client.force_login(recording.session.user)
        response = self.client.get(
            reverse("practice:session_detail", args=[recording.session.pk])
        )
        self.assertContains(response, "Feedback on your playing is not available yet")
        self.assertNotContains(response, "Analysis:")
        self.assertNotContains(response, "Re-analyze")
        self.assertNotContains(response, "Sub-4")
