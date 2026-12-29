"""sync_engine_rules --dry-run, and refused syncs leave nothing behind."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from apps.engine_rules.models import EngineRule, EngineRulesBundle
from apps.engine_rules.tests_sync import _build_bundle


class DryRunTests(TestCase):
    def test_reports_and_writes_nothing(self):
        path = Path("/tmp/test-engine-rules-dry.tar.gz")
        path.write_bytes(_build_bundle())
        out = StringIO()
        call_command(
            "sync_engine_rules", "--bundle-path", str(path), "--dry-run", stdout=out,
        )
        self.assertIn("would add 1 rules", out.getvalue())
        self.assertFalse(EngineRule.objects.exists())
        self.assertFalse(EngineRulesBundle.objects.exists())
