"""Permission helpers for the charts app (epic #96 sub-ticket c / #137).

Centralizes "can user X view/share Songbook Y?" so views + templates
don't re-implement the visibility + share + studio-member join.
"""

from __future__ import annotations

from django.db.models import Q

from .models import Song, Songbook, SongbookShare, SongbookVisibility


def can_access_songbook(user, songbook: Songbook) -> bool:
    """True if ``user`` may read the Songbook.

    Access paths:
    - Songbook is public (open to any authenticated user)
    - User is the owner
    - User is a recipient of any SongbookShare for this Songbook
    - Visibility is studio AND user is a member of the linked Studio
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return False

    if songbook.visibility == SongbookVisibility.PUBLIC:
        return True

    if songbook.owner_id and songbook.owner_id == user.pk:
        return True

    if SongbookShare.objects.filter(
        songbook=songbook, recipient=user,
    ).exists():
        return True

    if (
        songbook.visibility == SongbookVisibility.STUDIO
        and songbook.studio_id is not None
    ):
        # Lazy import — keeps apps.charts decoupled from apps.practice
        # at module load.
        from apps.practice.models import StudioMember, StudioRole

        return StudioMember.objects.filter(
            studio_id=songbook.studio_id,
            user=user,
        ).exclude(role=StudioRole.BANNED).exists()

    return False


def visible_songs(user):
    """Songs ``user`` may list or read.

    A song that came from a PDF upload belongs to the uploader. Others see it
    only if its songbook is shared with them (directly or through a studio),
    or the songbook's owner has made that book public. Sitting in an ownerless
    public book does not publish an upload.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return Song.objects.none()

    from apps.practice.models import StudioMember, StudioRole

    studios = (
        StudioMember.objects.filter(user=user)
        .exclude(role=StudioRole.BANNED)
        .values("studio_id")
    )
    shared = SongbookShare.objects.filter(recipient=user).values("songbook_id")
    mine = (
        Q(import_run__user=user)
        | Q(songbook__owner=user)
        | Q(songbook_id__in=shared)
        | Q(songbook__visibility=SongbookVisibility.STUDIO,
            songbook__studio_id__in=studios)
    )
    not_an_upload = Q(import_run__isnull=True) & (
        Q(songbook__isnull=True) | Q(songbook__visibility=SongbookVisibility.PUBLIC)
    )
    published_by_owner = Q(
        songbook__visibility=SongbookVisibility.PUBLIC,
        songbook__owner__isnull=False,
    )
    return Song.objects.filter(mine | not_an_upload | published_by_owner)


def can_access_song(user, song) -> bool:
    return song is not None and visible_songs(user).filter(pk=song.pk).exists()


def is_songbook_owner(user, songbook: Songbook) -> bool:
    """True if ``user`` owns the Songbook."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    return songbook.owner_id == user.pk


__all__ = [
    "can_access_song", "can_access_songbook", "is_songbook_owner", "visible_songs",
]
