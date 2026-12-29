"""Celery tasks for the audio pipeline (#235).

First task: ``render_backing`` — produces a deterministic backing
backing track (MP3) for a Song using the MuseScore CLI.

Per epic #232 design:
1. Generate MusicXML from the Song (via apps.audio.musicxml)
2. Write MusicXML to a tempfile
3. Invoke the mscore CLI. MuseScore 4 has no soundfont option, so it uses
   its own configured sound; the SoundBank only keys the row
4. Content-address the output MP3 under MEDIA_ROOT/backings/
5. update_or_create BackingTrack row keyed on
   (song, bank, tempo_bpm, key)

The MuseScore binary is already shipped in the worker image (Phase
4-MS uses ``mscore`` for the .mscz round-trip).
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path

from celery import shared_task
from django.conf import settings
from django.utils.text import slugify

from apps.audio.models import SoundBank
from apps.audio.musicxml import song_to_musicxml
from apps.audio.storage import store_rendered_backing
from apps.charts.models import Song
from apps.practice.models import BackingTrack, PracticeSession
from ingest.musescore.parser import _find_mscore


log = logging.getLogger(__name__)


MSCORE_BIN_DEFAULT = "mscore"
RENDER_TIMEOUT_SECONDS = 300  # 5 min — bounds runaway renders


def _mscore_binary() -> str:
    """The worker image sets ELLINGTON_OMR_MSCORE_BIN / ELLINGTON_MSCORE_BIN."""
    return (
        getattr(settings, "ELLINGTON_OMR_MSCORE_BIN", None)
        or _find_mscore()
        or MSCORE_BIN_DEFAULT
    )


class RenderFailure(RuntimeError):
    """Raised when the MuseScore CLI exits non-zero."""


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def render_backing(
    self,
    song_id: int,
    bank_id: int | None = None,
    tempo_bpm: int | None = None,
    key: str | None = None,
    session_id: int | None = None,
) -> int:
    """Render a backing track for a Song → BackingTrack pk.

    One row per (song, bank, tempo, key), re-rendered when the song has
    changed since. With ``session_id`` the track is attached to that
    practice session.
    """
    song = Song.objects.get(pk=song_id)
    bank = SoundBank.objects.get(pk=bank_id) if bank_id else None

    effective_tempo = tempo_bpm or song.default_tempo_bpm
    effective_key = key or song.key or ""

    existing = BackingTrack.objects.filter(
        song=song,
        bank=bank,
        tempo_bpm=effective_tempo,
        key=effective_key,
        updated_at__gte=song.updated_at,
    ).exclude(audio_ref="").first()
    if existing is not None:
        _attach(existing, session_id)
        return existing.pk

    musicxml = song_to_musicxml(
        song, tempo_bpm=effective_tempo, key=effective_key or None,
    )

    with tempfile.TemporaryDirectory(prefix="ellington-render-") as tmp_dir:
        tmp = Path(tmp_dir)
        xml_path = tmp / "in.musicxml"
        xml_path.write_text(musicxml, encoding="utf-8")
        # MP3: WAV export fails (exit 51) in the worker container.
        audio_path = tmp / "out.mp3"

        cmd = [_mscore_binary(), "-o", str(audio_path), str(xml_path)]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=RENDER_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RenderFailure(
                f"MuseScore render timed out after {RENDER_TIMEOUT_SECONDS}s "
                f"for song={song.slug}"
            ) from exc

        if result.returncode != 0 or not audio_path.exists():
            raise RenderFailure(
                f"MuseScore render failed (rc={result.returncode}) "
                f"for song={song.slug}: "
                f"stderr={result.stderr[:512]!r}"
            )

        stored = store_rendered_backing(audio_path)

    # "#" would be lost by slugify and collide C# with C.
    key_slug = slugify(effective_key.replace("#", "sharp")) or "nokey"
    bank_slug = bank.sha256[:8] if bank else "mscore"
    backing, _ = BackingTrack.objects.update_or_create(
        slug=f"render-{song.pk}-{bank_slug}-{effective_tempo or 'auto'}-{key_slug}",
        defaults={
            "song": song,
            "bank": bank,
            "tempo_bpm": effective_tempo,
            "key": effective_key,
            "title": f"{song.title} (backing track)"[:255],
            "audio_ref": stored.file_ref,
            "time_signature": song.time_signature or "4/4",
        },
    )
    _attach(backing, session_id)
    return backing.pk


def _attach(backing: BackingTrack, session_id: int | None) -> None:
    if session_id:
        PracticeSession.objects.filter(
            pk=session_id, song_id=backing.song_id,
        ).update(backing_track=backing)


def dispatch_backing_render(session: PracticeSession) -> bool:
    """Queue a render for a session's chart. False if it could not be queued."""
    try:
        render_backing.delay(
            song_id=session.song_id,
            tempo_bpm=session.tempo_bpm,
            key=session.song.key or None,
            session_id=session.pk,
        )
    except Exception:  # noqa: BLE001 — broker errors must not crash views
        log.exception("could not queue backing render for session %s", session.pk)
        return False
    return True
