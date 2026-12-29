"""Advisor confirmation of a voicing's shape and name (#299)."""

from __future__ import annotations

import secrets

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from apps.core.models import UserProfile
from apps.voicings.models import VoicingConfirmation
from apps.voicings.tests import _make_bundle, _make_voicing

User = get_user_model()


def _user(username, **extra):
    return User.objects.create_user(
        username=username, password=secrets.token_urlsafe(16), **extra
    )


class VoicingConfirmationTests(TestCase):
    def setUp(self):
        self.voicing = _make_voicing(_make_bundle())
        self.advisor = _user("advisor")
        UserProfile.objects.create(user=self.advisor, is_pedagogue=True)
        self.detail = reverse("voicings:voicing_detail", args=[self.voicing.pk])
        self.url = reverse("voicings:confirm_voicing", args=[self.voicing.pk])

    def test_advisor_saves_and_revises(self):
        self.client.force_login(self.advisor)
        self.assertContains(self.client.get(self.detail), "Your confirmation")
        self.client.post(self.url, {"shape_judgement": "yes", "name_judgement": "no",
                                    "suggested_name": "Cmaj7 shell"})
        self.client.post(self.url, {"shape_judgement": "no", "name_judgement": "no"})
        row = VoicingConfirmation.objects.get()
        self.assertEqual((row.shape_judgement, row.name_judgement), ("no", "no"))
        self.assertEqual(row.voicing_id, self.voicing.voicing_id)

    def test_general_user_cannot_confirm(self):
        self.client.force_login(_user("general"))
        self.assertNotContains(self.client.get(self.detail), "Your confirmation")
        response = self.client.post(self.url, {"shape_judgement": "yes"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(VoicingConfirmation.objects.exists())

    def test_empty_or_unknown_input_is_not_saved(self):
        self.client.force_login(self.advisor)
        self.client.post(self.url, {})
        self.client.post(self.url, {"shape_judgement": "maybe"})
        self.assertFalse(VoicingConfirmation.objects.exists())

    def test_judgement_survives_account_deletion(self):
        self.client.force_login(self.advisor)
        self.client.post(self.url, {"name_judgement": "yes"})
        self.advisor.delete()
        self.assertIsNone(VoicingConfirmation.objects.get().user)


class MakePedagogueActionTests(TestCase):
    def test_admin_action_grants_role_and_cms_group(self):
        admin = _user("boss", is_staff=True, is_superuser=True)
        target = _user("newcomer")
        self.client.force_login(admin)
        self.client.post(
            reverse("admin:auth_user_changelist"),
            {"action": "mark_as_pedagogue", "_selected_action": [target.pk]},
        )
        self.assertTrue(UserProfile.objects.get(user=target).is_pedagogue)
        self.assertTrue(
            Group.objects.get(name="Pedagogue").user_set.filter(pk=target.pk).exists()
        )
