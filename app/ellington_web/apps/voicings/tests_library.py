"""sync_library: one pinned release, all or nothing (plugin#659)."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase

from apps.engine_rules.models import EngineRule
from apps.styles.models import Master, Style
from apps.voicings.management.commands.sync_library import Command
from apps.voicings.models import VoicingBundle


def _tar(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, doc in files.items():
            data = json.dumps(doc).encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _release(sha, version, style_name, rule_id):
    voicing = {
        "id": "v1", "name": "C", "chord_quality": "maj7", "root": "C",
        "category": "shell", "strings": 6, "fret_number": 1, "visible_frets": 4,
    }
    assets = {
        "voicings-library.json": json.dumps({
            "manifest": {"plugin_commit_sha": sha, "total_voicings": 1},
            "voicings": [voicing],
        }).encode(),
        "catalogs.tar.gz": _tar({
            "styles.json": {"schemaVersion": "v1", "styles": [{"id": "swing", "name": style_name}]},
            "idioms.json": {"schemaVersion": "v1", "idioms": []},
            "masters.json": {"schemaVersion": "v1", "masters": [{"id": "joe-pass", "name": "Joe Pass"}]},
        }),
        "engine-rules-bundle.tar.gz": _tar({
            "masters/joe-pass/book/derived/engine-rules.json": {
                "engine_rules": [{"rule_id": rule_id, "preference": 1}],
            },
        }),
        "manifest.json": json.dumps({
            "schema_version": "0.2", "bundle_version": version,
            "plugin_commit_sha": sha, "built_at": "2026-12-30T00:00:00+00:00",
            "total_rules": 1,
        }).encode(),
    }
    assets["library-manifest.json"] = json.dumps({
        "assets": {n: hashlib.sha256(d).hexdigest() for n, d in assets.items()},
    }).encode()
    return assets


def _sync(assets, **options):
    out = StringIO()
    with mock.patch.object(Command, "_fetch", lambda self, url: assets[url.rsplit("/", 1)[1]]):
        call_command("sync_library", release="library-v1", stdout=out, **options)
    return out.getvalue()


def _state():
    return (
        VoicingBundle.objects.get(is_active=True).plugin_commit_sha[0],
        Style.objects.get(slug="swing").name,
        list(EngineRule.objects.filter(is_active=True).values_list("rule_id", flat=True)),
    )


ONE = ("a" * 40, "1.0.0", "Swing", "r1")
TWO = ("b" * 40, "2.0.0", "Swing 2", "r2")


class SyncLibraryTests(TestCase):
    def test_load_then_roll_back(self):
        _sync(_release(*ONE))
        self.assertEqual(_state(), ("a", "Swing", ["r1"]))
        _sync(_release(*TWO))
        self.assertEqual(_state(), ("b", "Swing 2", ["r2"]))
        _sync(_release(*ONE))
        self.assertEqual(_state(), ("a", "Swing", ["r1"]))

    def test_dry_run_writes_nothing(self):
        self.assertIn("nothing was written", _sync(_release(*ONE), dry_run=True))
        self.assertFalse(VoicingBundle.objects.exists())
        self.assertFalse(Master.objects.filter(slug="joe-pass", is_placeholder=False).exists())
        self.assertFalse(EngineRule.objects.exists())

    def test_bad_checksum_writes_nothing(self):
        assets = _release(*ONE)
        assets["manifest.json"] += b" "
        with self.assertRaises(CommandError):
            _sync(assets)
        self.assertFalse(VoicingBundle.objects.exists())

    def test_records_release_url(self):
        _sync(_release(*ONE))
        self.assertTrue(VoicingBundle.objects.get().source_url.startswith("https://"))

    def test_a_skipped_rule_fails_the_load(self):
        with self.assertRaises(CommandError):
            _sync(_release("a" * 40, "1.0.0", "Swing", ""))
        self.assertFalse(VoicingBundle.objects.exists())

    def test_late_failure_undoes_earlier_steps(self):
        _sync(_release(*ONE))
        assets = _release(*TWO)
        with mock.patch(
            "apps.engine_rules.management.commands.sync_engine_rules.Command._upsert_rules",
            side_effect=RuntimeError("boom"),
        ), self.assertRaises(RuntimeError):
            _sync(assets)
        self.assertEqual(_state(), ("a", "Swing", ["r1"]))
