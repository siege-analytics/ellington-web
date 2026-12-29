"""Signed-in file responses for practice audio.

Production runs with DEBUG off and nothing else serves MEDIA_ROOT, so audio
goes through a view that checks who is asking. Byte ranges are answered
because Safari will not play audio without them.
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from django.http import FileResponse, Http404, HttpRequest, HttpResponse

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def audio_response(request: HttpRequest, path: Path) -> HttpResponse:
    if not path.is_file():
        raise Http404("audio file not found")
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    size = path.stat().st_size
    match = _RANGE_RE.match(request.headers.get("Range", ""))
    if match and any(match.groups()):
        first, last = match.groups()
        if first:
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
        else:
            start, end = max(size - int(last), 0), size - 1
        if start >= size or start > end:
            response = HttpResponse(status=416)
            response["Content-Range"] = f"bytes */{size}"
            return response
        # Cap each piece; players ask for the next one.
        end = min(end, start + 2 * 1024 * 1024 - 1)
        with path.open("rb") as handle:
            handle.seek(start)
            body = handle.read(end - start + 1)
        response = HttpResponse(body, status=206, content_type=content_type)
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
    else:
        response = FileResponse(path.open("rb"), content_type=content_type)
    response["Accept-Ranges"] = "bytes"
    response["Cache-Control"] = "private, max-age=3600"
    return response
