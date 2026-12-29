"""Corpus reference blocks (#200, #202)."""

from __future__ import annotations

import secrets

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.cms.models import MasterProfilePage
from apps.engine_rules.models import EngineRule, EngineRulesBundle
from apps.styles.models import Master
from apps.voicings.models import Voicing, VoicingBundle

User = get_user_model()


class CorpusReferenceBlockTests(TestCase):
    def setUp(self):
        master = Master.objects.get(slug="joe-pass")
        bundle = EngineRulesBundle.objects.create(
            bundle_version="1.0.0",
            schema_version="1.0",
            plugin_commit_sha="a" * 40,
            built_at=timezone.now(),
            total_rules=1,
            manifest={},
        )
        self.rule = EngineRule.objects.create(
            bundle=bundle, master=master, work_id="w", rule_id="r1",
            name="Keep the bass moving", preference=1,
            when_predicate={}, then_action={},
        )
        voicing_bundle = VoicingBundle.objects.create(
            plugin_commit_sha="a" * 40,
            built_at=timezone.now(),
            total_voicings=1,
            raw_top_level={},
        )
        self.voicing = Voicing.objects.create(
            bundle=voicing_bundle, voicing_id="v1", name="Test shell",
            chord_quality="maj7", root="C", category="shell", strings=6,
            fret_number=3, visible_frets=4, dots=[{"string": 5, "fret": 1}],
        )
        self.page = MasterProfilePage.objects.get(slug="joe-pass")
        self.page.body = [
            ("engine_rule_reference", "joe-pass/w/r1"),
            ("voicing_reference", "v1"),
        ]
        self.page.save()
        self.user = User.objects.create_user(
            username="reader", password=secrets.token_urlsafe(16),
        )

    def test_signed_in_reader_sees_live_corpus(self):
        self.client.force_login(self.user)
        response = self.client.get("/masters/joe-pass/")
        self.assertContains(response, "Keep the bass moving")
        self.assertContains(response, "rule-token--weak-recommend")
        self.assertContains(response, "<svg")
        self.assertContains(response, "Test shell")

    def test_anonymous_reader_sees_no_corpus_text(self):
        response = self.client.get("/masters/joe-pass/")
        self.assertContains(response, "to see this rule")
        self.assertNotContains(response, "Keep the bass moving")
        self.assertNotContains(response, "Test shell")

    def test_retired_rows_fall_back(self):
        EngineRule.objects.update(is_active=False)
        Voicing.objects.update(is_active=False)
        self.client.force_login(self.user)
        response = self.client.get("/masters/joe-pass/")
        self.assertContains(response, "This rule is no longer")
        self.assertContains(response, "This voicing is no longer")

    def test_unknown_key_is_rejected(self):
        block = MasterProfilePage.body.field.stream_block.child_blocks[
            "voicing_reference"
        ]
        self.assertEqual(block.clean("v1"), "v1")
        with self.assertRaises(ValidationError):
            block.clean("nope")
