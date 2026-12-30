"""``manage.py sync_library --release library-vX.Y.Z`` (plugin#659).

Loads everything one plugin library release carries (voicings, styles, idioms,
masters, engine rules) in a single transaction: every asset is downloaded and
checked against the sha256 in ``library-manifest.json`` first, and a failure
anywhere leaves the database as it was.

Running an earlier tag again rolls back voicings and engine rules exactly.
Catalog rows go back to the earlier content, but a style, idiom or master
added by the newer release stays, because the catalog sync never deletes.
"""

from __future__ import annotations

import hashlib
import json
import re
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.voicings.models import VoicingBundle

RELEASE_URL = (
    "https://github.com/siege-analytics/musescore4-chord-library-plugin"
    "/releases/download/{tag}/{name}"
)
MANIFEST = "library-manifest.json"
ASSETS = (
    "voicings-library.json",
    "catalogs.tar.gz",
    "engine-rules-bundle.tar.gz",
    "manifest.json",
)
CATALOGS = ("styles.json", "idioms.json", "masters.json")
APP_CHORD_QUALITIES = Path(__file__).resolve().parents[2] / "chord_qualities.json"


class Command(BaseCommand):
    help = (
        "Load one plugin library release (voicings, catalogs, engine rules)"
        " atomically. Pass an earlier tag to roll back."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("--release", required=True)
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Download, check and report what would change; write nothing.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Passed to sync_engine_rules: allow dropping over half the rules.",
        )

    def handle(self, *args, **options) -> None:
        tag = options["release"]
        if not re.fullmatch(r"library-v[0-9A-Za-z.+-]+", tag):
            raise CommandError("A library release tag looks like library-v1.0.0.")
        dry_run = options["dry_run"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._download(tag, root)
            data = root / "data"
            data.mkdir()
            self._extract(root / "catalogs.tar.gz", data)
            # Both checks run before anything is written.
            self._require_ids(data)
            self._compare_chord_qualities(data / "chord-qualities.json")
            with transaction.atomic():
                call_command(
                    "sync_voicings",
                    local_path=str(root / "voicings-library.json"),
                    dry_run=dry_run,
                    stdout=self.stdout,
                )
                # Record where the voicings came from, not the temporary file.
                VoicingBundle.objects.filter(
                    source_url=f"file://{(root / 'voicings-library.json').resolve()}"
                ).update(source_url=RELEASE_URL.format(tag=tag, name="voicings-library.json"))
                # Before the rules: a rule is skipped when its master is missing.
                call_command(
                    "sync_plugin_catalogs",
                    plugin_data_dir=str(data),
                    stdout=self.stdout,
                )
                call_command(
                    "sync_engine_rules",
                    bundle_path=str(root / "engine-rules-bundle.tar.gz"),
                    manifest_path=str(root / "manifest.json"),
                    dry_run=dry_run,
                    force=options["force"],
                    strict=True,
                    stdout=self.stdout,
                )
                if dry_run:
                    transaction.set_rollback(True)
        if dry_run:
            self.stdout.write(f"DRY RUN of {tag}: nothing was written.")
        else:
            self.stdout.write(self.style.SUCCESS(f"Library {tag} loaded."))

    def _fetch(self, url: str) -> bytes:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.read()

    def _download(self, tag: str, root: Path) -> None:
        def get(name: str) -> bytes:
            try:
                return self._fetch(RELEASE_URL.format(tag=tag, name=name))
            except OSError as exc:
                raise CommandError(f"Could not download {name} of {tag}: {exc}")

        sums = json.loads(get(MANIFEST)).get("assets", {})
        for name in ASSETS:
            content = get(name)
            if hashlib.sha256(content).hexdigest() != sums.get(name):
                raise CommandError(
                    f"Checksum mismatch for {name} of {tag}. Nothing imported."
                )
            (root / name).write_bytes(content)

    def _extract(self, archive: Path, target: Path) -> None:
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                # Fixed names only, so an archive cannot write elsewhere.
                if member.isfile() and member.name in (*CATALOGS, "chord-qualities.json"):
                    (target / member.name).write_bytes(tar.extractfile(member).read())
        missing = [name for name in CATALOGS if not (target / name).is_file()]
        if missing:
            raise CommandError(f"Release is missing catalogs: {', '.join(missing)}")

    def _require_ids(self, data: Path) -> None:
        """The catalog sync skips an entry with no id; a release must not."""
        for name in CATALOGS:
            key = name.removesuffix(".json")
            entries = json.loads((data / name).read_bytes()).get(key) or []
            if isinstance(entries, list) and not all(e.get("id") for e in entries):
                raise CommandError(f"{name} has an entry with no id. Nothing imported.")

    def _compare_chord_qualities(self, released: Path) -> None:
        """The app ships its own copy of the chord qualities; say if it is behind."""
        if released.is_file() and json.loads(released.read_bytes()) != json.loads(
            APP_CHORD_QUALITIES.read_bytes()
        ):
            self.stdout.write(self.style.WARNING(
                "chord-qualities.json in this release differs from the app's copy;"
                " update the app to pick it up."
            ))
