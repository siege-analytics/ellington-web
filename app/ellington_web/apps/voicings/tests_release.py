"""sync_voicings --release: checksum and rollback (plugin#659)."""

from __future__ import annotations

import hashlib
import json
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase

from apps.voicings.management.commands.sync_voicings import Command
from apps.voicings.models import VoicingBundle


def _library(sha):
    row = {
        "id": "v1", "name": "C", "chord_quality": "maj7", "root": "C",
        "category": "shell", "strings": 6, "fret_number": 1,
        "visible_frets": 4,
    }
    return json.dumps({
        "manifest": {"plugin_commit_sha": sha, "total_voicings": 1},
        "voicings": [row],
    }).encode()


def _sync(tag, data, checksum=None):
    checksum = checksum or hashlib.sha256(data).hexdigest()

    def fetch(self, url):
        assert f"/{tag}/" in url
        if url.endswith(".sha256"):
            return f"{checksum}  voicings-library.json\n".encode()
        return data

    with mock.patch.object(Command, "_fetch", fetch):
        call_command("sync_voicings", release=tag)


def _active():
    return VoicingBundle.objects.get(is_active=True).plugin_commit_sha


class ReleaseSyncTests(TestCase):
    def test_import_then_roll_back(self):
        _sync("library-v1", _library("a" * 40))
        _sync("library-v2", _library("b" * 40))
        self.assertEqual(_active(), "b" * 40)
        _sync("library-v1", _library("a" * 40))
        self.assertEqual(_active(), "a" * 40)
        self.assertEqual(VoicingBundle.objects.count(), 2)

    def test_bad_checksum_imports_nothing(self):
        with self.assertRaises(CommandError):
            _sync("library-v1", _library("a" * 40), checksum="0" * 64)
        self.assertFalse(VoicingBundle.objects.exists())

    def test_engine_rules_tag_is_refused(self):
        with self.assertRaises(CommandError):
            call_command("sync_voicings", release="engine-rules-v0.4.0")


class DryRunTests(TestCase):
    def test_reports_and_writes_nothing(self):
        out = StringIO()
        data = _library("a" * 40)
        with mock.patch.object(Command, "_fetch", lambda self, url: (
            hashlib.sha256(data).hexdigest().encode()
            if url.endswith(".sha256") else data
        )):
            call_command(
                "sync_voicings", release="library-v1", dry_run=True, stdout=out,
            )
        self.assertIn("would add 1 voicings, remove 0", out.getvalue())
        self.assertFalse(VoicingBundle.objects.exists())
