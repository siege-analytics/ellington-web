"""Serving for CMS images.

``/media/`` as a whole is not public: practice recordings and backing tracks
live there and go through the permission views in ``apps.practice.media``.
Only Wagtail's image folders are reachable by path.
"""

from pathlib import Path

from django.conf import settings
from django.http import Http404
from django.views.decorators.http import require_safe
from django.views.static import serve


@require_safe
def cms_image(request, folder: str, path: str):
    """Renditions (``images``) are page content; originals are for staff."""
    if folder == "original_images" and not request.user.is_staff:
        raise Http404
    return serve(request, path, document_root=Path(settings.MEDIA_ROOT) / folder)
