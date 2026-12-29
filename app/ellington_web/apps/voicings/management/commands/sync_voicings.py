"""``manage.py sync_voicings`` — ingest the plugin's voicings.json.

Workflow::

    python manage.py sync_voicings \\
        [--source-url <url>] \\
        [--local-path /tmp/voicings.json] \\
        [--plugin-sha <40-hex>] \\
        [--built-at 2026-06-24T13:00:00Z]

Exactly one of ``--source-url`` and ``--local-path`` should be
supplied; if neither is, the command reads
``settings.VOICINGS_SOURCE_URL`` (default: develop raw on GitHub).

Bundle provenance comes from the file's ``manifest`` block, and the
command-line flags override it:

- ``plugin_commit_sha``: ``--plugin-sha``, else the manifest. With
  neither, or anything but 40 hex characters, nothing is imported.
- ``built_at``: ``--built-at``, else the manifest, else local-file mtime,
  else ``timezone.now()``.
- ``total_voicings``: if the manifest states it, the rows must match.

Idempotent on ``(plugin_commit_sha,)``: re-running with the same SHA
short-circuits to the existing bundle.

After ingest, sets ``is_active=False`` on every prior active bundle
+ its voicings, and ``is_active=True`` on the new one.

Refs: #186 Phase 2 (this command), plugin schema/voicings.schema.json
(locked contract).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.voicings.models import Voicing, VoicingBundle


DEFAULT_SOURCE_URL = (
    "https://raw.githubusercontent.com/siege-analytics/"
    "musescore4-chord-library-plugin/develop/plugin/data/voicings.json"
)


RELEASE_ASSET_URL = (
    "https://github.com/siege-analytics/musescore4-chord-library-plugin"
    "/releases/download/{tag}/voicings-library.json"
)


class Command(BaseCommand):
    help = (
        "Sync the chord-library plugin's voicings.json corpus into "
        "Postgres. Idempotent on plugin_commit_sha."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("--source-url", default=None)
        parser.add_argument("--local-path", default=None)
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Load, validate and report what would change; write nothing.",
        )
        parser.add_argument(
            "--release",
            default=None,
            help="Plugin library release tag (library-vX.Y.Z). Downloads"
            " that release's catalog and checks its sha256. Passing an"
            " earlier tag again rolls back to it.",
        )
        parser.add_argument(
            "--plugin-sha",
            default=None,
            help="40-hex plugin commit SHA. Overrides the file's"
            " manifest; required when the manifest has none.",
        )
        parser.add_argument(
            "--built-at",
            default=None,
            help="ISO-8601 timestamp. Defaults to file mtime (local"
            " mode) or now() (URL mode).",
        )

    def handle(self, *args, **options) -> None:
        local_path = options.get("local_path")
        source_url = options.get("source_url")
        plugin_sha = options.get("plugin_sha")
        built_at_raw = options.get("built_at")

        release = options.get("release")
        if sum(map(bool, (local_path, source_url, release))) > 1:
            raise CommandError(
                "Pass only one of --release, --source-url and --local-path."
            )

        if release:
            payload, source_descriptor = self._load_release(release)
            mtime = None
        elif local_path:
            payload, source_descriptor, mtime = self._load_local(local_path)
        else:
            url = source_url or getattr(
                settings, "VOICINGS_SOURCE_URL", DEFAULT_SOURCE_URL,
            )
            payload, source_descriptor = self._load_url(url)
            mtime = None

        if not isinstance(payload, dict) or "voicings" not in payload:
            raise CommandError(
                "voicings.json missing top-level 'voicings' key — "
                "plugin schema contract violated."
            )

        voicings = payload["voicings"]
        if not isinstance(voicings, list) or not voicings:
            raise CommandError("voicings array empty or not a list.")

        manifest = payload.get("manifest") or {}
        plugin_sha = plugin_sha or manifest.get("plugin_commit_sha")
        if not re.fullmatch(r"[0-9a-f]{40}", plugin_sha or ""):
            raise CommandError(
                "No plugin commit SHA: the file's manifest has none and"
                " --plugin-sha was not given (40 hex characters)."
                " Nothing imported."
            )
        stated = manifest.get("total_voicings")
        if stated is not None and stated != len(voicings):
            raise CommandError(
                f"Manifest says {stated} voicings, file has {len(voicings)}."
                " Nothing imported."
            )
        built_at_raw = built_at_raw or manifest.get("built_at")

        if built_at_raw:
            built_at = datetime.fromisoformat(built_at_raw.replace("Z", "+00:00"))
        elif mtime is not None:
            built_at = mtime
        else:
            from django.utils import timezone as djtz
            built_at = djtz.now()

        existing = VoicingBundle.objects.filter(
            plugin_commit_sha=plugin_sha,
        ).first()
        if options.get("dry_run"):
            current = set(
                Voicing.objects.filter(is_active=True).values_list(
                    "voicing_id", flat=True
                )
            )
            incoming = (
                set(existing.voicings.values_list("voicing_id", flat=True))
                if existing
                else {v["id"] for v in voicings}
            )
            self.stdout.write(
                f"DRY RUN, nothing written: bundle {plugin_sha[:8]} would add "
                f"{len(incoming - current)} voicings, remove "
                f"{len(current - incoming)}, keep {len(current & incoming)}."
            )
            return

        if existing:
            if existing.is_active:
                self.stdout.write(
                    f"Bundle {plugin_sha[:8]} already imported "
                    f"({existing.total_voicings} voicings). No-op."
                )
                return
            with transaction.atomic():
                self._activate(existing)
            self.stdout.write(
                self.style.SUCCESS(
                    f"Reactivated bundle {plugin_sha[:8]}: "
                    f"{existing.total_voicings} voicings active."
                )
            )
            return

        raw_top_level = {k: v for k, v in payload.items() if k != "voicings"}

        with transaction.atomic():
            bundle = VoicingBundle.objects.create(
                plugin_commit_sha=plugin_sha,
                source_url=source_descriptor[:512],
                built_at=built_at,
                total_voicings=len(voicings),
                raw_top_level=raw_top_level,
                is_active=False,
            )

            rows = [
                Voicing(
                    bundle=bundle,
                    voicing_id=v["id"],
                    name=v["name"],
                    chord_quality=v["chord_quality"],
                    root=v["root"],
                    category=v["category"],
                    suitable_modes=v.get("suitableModes", []),
                    strings=v["strings"],
                    tuning=v.get("tuning", ""),
                    fret_number=v["fret_number"],
                    visible_frets=v["visible_frets"],
                    dots=v.get("dots", []),
                    mutes=v.get("mutes", []),
                    open_strings=v.get("open", []),
                    notes=v.get("notes", []),
                    intervals=v.get("intervals", []),
                    tags=v.get("tags", []),
                    also_qualities=v.get("also_qualities", []),
                    shape_id=v.get("shape_id", ""),
                    is_active=False,
                )
                for v in voicings
            ]
            Voicing.objects.bulk_create(rows, batch_size=500)

            inserted = Voicing.objects.filter(bundle=bundle).count()
            if inserted != len(voicings):
                raise CommandError(
                    f"Row count mismatch: expected {len(voicings)}, "
                    f"got {inserted}. Rolling back."
                )

            self._activate(bundle)

        self.stdout.write(
            self.style.SUCCESS(
                f"Imported bundle {plugin_sha[:8]}: {len(voicings)} "
                f"voicings active."
            )
        )

    def _activate(self, bundle) -> None:
        """Make ``bundle`` the only active one. Call inside a transaction."""
        VoicingBundle.objects.exclude(pk=bundle.pk).update(is_active=False)
        Voicing.objects.exclude(bundle=bundle).update(is_active=False)
        bundle.is_active = True
        bundle.save(update_fields=["is_active"])
        Voicing.objects.filter(bundle=bundle).update(is_active=True)

    def _fetch(self, url: str) -> bytes:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.read()

    def _load_release(self, tag: str):
        if not re.fullmatch(r"library-v[0-9A-Za-z.+-]+", tag):
            raise CommandError("A library release tag looks like library-v1.0.0.")
        url = RELEASE_ASSET_URL.format(tag=tag)
        try:
            data = self._fetch(url)
            expected = self._fetch(url + ".sha256").split()[0].decode()
        except (OSError, IndexError) as exc:
            raise CommandError(f"Could not download release {tag}: {exc}")
        if hashlib.sha256(data).hexdigest() != expected:
            raise CommandError(
                f"Checksum mismatch for release {tag}. Nothing imported."
            )
        return json.loads(data), url

    # ---------------------------------------------------------------
    # I/O helpers
    # ---------------------------------------------------------------

    def _load_local(self, path: str) -> tuple[dict, str, datetime]:
        p = Path(path)
        if not p.exists():
            raise CommandError(f"Local voicings.json not found: {path}")
        with p.open() as f:
            payload = json.load(f)
        mtime = datetime.fromtimestamp(os.path.getmtime(p), tz=timezone.utc)
        return payload, f"file://{p.resolve()}", mtime

    def _load_url(self, url: str) -> tuple[dict, str]:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "ellington-web sync_voicings/1"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.load(resp)
        return payload, url
