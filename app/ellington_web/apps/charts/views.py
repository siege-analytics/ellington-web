"""Views for the charts UI (Phase 4-PDF / #82).

Owner-only enforcement on list and detail — practitioners only see
their own ChartImports. Anonymous → login redirect; authenticated
non-owner accessing someone else's ChartImport → 404 (avoiding
existence-leak via 403).
"""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from .forms import PDFUploadForm
from .models import ChartImport, ChartImportStatus
from .tasks import dispatch_pdf_chart


@login_required
@require_http_methods(["GET", "POST"])
def upload_pdf_chart(request):
    """PDF upload form view at /charts/upload-pdf/."""
    if request.method == "POST":
        form = PDFUploadForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            try:
                chart_import, dispatched = form.save(user=request.user)
            except ValueError as exc:
                # store_pdf_upload's magic-byte sniff raises ValueError
                # for non-PDF content. Surface to the form layer.
                form.add_error("pdf", str(exc))
            else:
                if dispatched:
                    messages.success(
                        request,
                        f"PDF queued for processing (import #{chart_import.pk}).",
                    )
                else:
                    messages.info(
                        request,
                        f"This PDF was already uploaded — opening existing import #{chart_import.pk}.",
                    )
                return HttpResponseRedirect(
                    reverse("charts:import_detail", args=[chart_import.pk])
                )
    else:
        form = PDFUploadForm(user=request.user)
    return render(request, "charts/upload.html", {"form": form})


@login_required
def chart_import_list(request):
    """Owner's ChartImport list at /charts/imports/.

    Filter by status via ``?status=<value>``; sticky to last filter via
    session storage so the practitioner doesn't lose context when
    navigating back from a detail page.
    """
    status_filter = request.GET.get("status", "").strip()
    valid_statuses = {choice[0] for choice in ChartImportStatus.choices}

    if status_filter and status_filter not in valid_statuses:
        status_filter = ""

    # Sticky filter behavior
    if status_filter:
        request.session["chart_import_status_filter"] = status_filter
    elif "status" not in request.GET:
        status_filter = request.session.get("chart_import_status_filter", "")

    qs = ChartImport.objects.filter(user=request.user).select_related("source_songbook")
    if status_filter:
        qs = qs.filter(status=status_filter)

    return render(request, "charts/import_list.html", {
        "imports": qs,
        "status_filter": status_filter,
        "statuses": ChartImportStatus.choices,
    })


@login_required
def chart_import_detail(request, pk: int):
    """ChartImport detail at /charts/imports/<pk>/. Owner-only.

    404 (not 403) on non-owner access to avoid leaking existence of
    other users' imports.
    """
    chart_import = get_object_or_404(
        ChartImport.objects.select_related("source_songbook"),
        pk=pk,
        user=request.user,
    )

    page_rows = _build_page_rows(chart_import)

    return render(request, "charts/import_detail.html", {
        "chart_import": chart_import,
        "page_rows": page_rows,
        "songs": chart_import.songs.all() if hasattr(chart_import, "songs") else [],
    })


@login_required
@require_POST
def chart_import_reprocess(request, pk: int):
    """POST-only re-process trigger. Mirrors recording_reanalyze
    pattern from #69."""
    chart_import = get_object_or_404(
        ChartImport, pk=pk, user=request.user,
    )

    page_idx_raw = request.POST.get("page_idx", "").strip()
    if page_idx_raw:
        # Per-page retry — clear that page's failure entry so the
        # orchestrator picks it up on the next pass. The Celery task
        # itself decides whether to support partial re-runs; v1 falls
        # back to a full dispatch and lets the worker skip succeeded
        # pages by SHA.
        try:
            page_idx = int(page_idx_raw)
        except ValueError:
            messages.error(request, "invalid page index")
            return redirect("charts:import_detail", pk=pk)

        failures = (chart_import.error_log or {}).get("page_failures", {})
        failures.pop(str(page_idx), None)
        chart_import.error_log = {
            **(chart_import.error_log or {}),
            "page_failures": failures,
        }
        chart_import.save(update_fields=["error_log"])
        messages.info(request, f"Page {page_idx} marked for re-processing.")
    else:
        messages.info(request, "Re-processing full PDF.")

    dispatch_pdf_chart(chart_import)
    return redirect("charts:import_detail", pk=pk)


def _build_page_rows(chart_import: ChartImport) -> list[dict]:
    """Build the per-page table rows for the detail view.

    Each row: {page_idx (int), status (str), warnings (list[str]),
    failure (str|None), song (Song|None)}. Driven by
    chart_import.page_count + error_log + the reverse Song relation.
    """
    if chart_import.page_count is None:
        return []

    error_log = chart_import.error_log or {}
    page_warnings = error_log.get("page_warnings", {}) or {}
    page_failures = error_log.get("page_failures", {}) or {}

    # Build a quick {page_idx → Song} lookup from chart_import.songs
    # via the page_idx_in_import attribute if it exists on Song.
    # Song model doesn't yet expose page_idx_in_import (lands in a
    # later orchestrator change). Fall back to no per-page Song
    # linkage; the row still renders the warnings + failure cleanly.
    page_to_song: dict[int, object] = {}
    for song in chart_import.songs.all():
        idx = getattr(song, "page_idx_in_import", None)
        if idx is not None:
            page_to_song[int(idx)] = song

    rows = []
    # Page keys are 1-based: that is what the orchestrator writes.
    for page_idx in range(1, chart_import.page_count + 1):
        key = str(page_idx)
        warnings = page_warnings.get(key, [])
        failure = page_failures.get(key)
        song = page_to_song.get(page_idx)
        if failure:
            status = "FAILED"
        elif song is not None:
            status = "OK"
        elif chart_import.status in (
            ChartImportStatus.PENDING, ChartImportStatus.QUEUED,
            ChartImportStatus.RUNNING,
        ):
            status = "PENDING"
        else:
            status = "UNKNOWN"
        rows.append({
            "page_idx": page_idx,
            "status": status,
            "warnings": warnings,
            "failure": failure,
            "song": song,
        })
    return rows


# ---------------------------------------------------------------------------
# Chart comments (epic #96 sub-ticket e / #114)
# ---------------------------------------------------------------------------


@login_required
@require_POST
def add_chart_comment(request):
    """POST a new chart comment. Exactly one of song_id / section_id /
    chord_event_id must be set; the view rejects all-blank and multiple."""
    from .models import ChartComment, ChordEvent, Section, Song

    song_id = (request.POST.get("song_id") or "").strip()
    section_id = (request.POST.get("section_id") or "").strip()
    chord_event_id = (request.POST.get("chord_event_id") or "").strip()
    body = (request.POST.get("body") or "").strip()

    if not body:
        return _redirect_back_with_message(
            request, "comment can't be empty", "error",
        )

    set_anchors = sum(1 for v in (song_id, section_id, chord_event_id) if v)
    if set_anchors != 1:
        return _redirect_back_with_message(
            request,
            "exactly one of song_id / section_id / chord_event_id required",
            "error",
        )

    song = section = chord_event = None
    if song_id:
        song = get_object_or_404(Song, pk=song_id)
    elif section_id:
        section = get_object_or_404(Section, pk=section_id)
    else:
        chord_event = get_object_or_404(ChordEvent, pk=chord_event_id)

    parent_id_raw = (request.POST.get("parent_id") or "").strip()
    parent = None
    if parent_id_raw:
        parent_qs = ChartComment.objects.filter(pk=parent_id_raw)
        if song:
            parent_qs = parent_qs.filter(song=song)
        elif section:
            parent_qs = parent_qs.filter(section=section)
        else:
            parent_qs = parent_qs.filter(chord_event=chord_event)
        parent = parent_qs.first()

    ChartComment.objects.create(
        song=song, section=section, chord_event=chord_event,
        author=request.user, body=body, parent=parent,
    )
    return _redirect_back_with_message(request, "comment posted", "success")


@login_required
@require_POST
def delete_chart_comment(request, comment_pk):
    """Soft-delete. Author OR Admin OR Pedagogue may delete."""
    from django.utils import timezone

    from apps.core.roles import is_admin, is_pedagogue

    from .models import ChartComment

    comment = get_object_or_404(ChartComment, pk=comment_pk)
    is_author = comment.author_id == request.user.pk
    can_moderate = is_admin(request.user) or is_pedagogue(request.user)
    if not (is_author or can_moderate):
        from django.http import HttpResponseForbidden

        return HttpResponseForbidden("You can't delete this comment.")

    if comment.deleted_at is None:
        comment.deleted_at = timezone.now()
        comment.save(update_fields=["deleted_at"])
    return _redirect_back_with_message(request, "comment deleted", "info")


@login_required
@require_POST
def edit_chart_comment(request, comment_pk):
    """Edit body. Author-only. Refuses deleted comments (410)."""
    from django.utils import timezone

    from .models import ChartComment

    comment = get_object_or_404(ChartComment, pk=comment_pk)
    if comment.author_id != request.user.pk:
        from django.http import HttpResponseForbidden

        return HttpResponseForbidden("You can only edit your own comment.")
    if comment.deleted_at is not None:
        from django.http import HttpResponseGone

        return HttpResponseGone("Comment is deleted.")

    body = (request.POST.get("body") or "").strip()
    if not body:
        return _redirect_back_with_message(
            request, "comment can't be empty", "error",
        )

    comment.body = body
    comment.edited_at = timezone.now()
    comment.save(update_fields=["body", "edited_at"])
    return _redirect_back_with_message(request, "comment edited", "success")


def _redirect_back_with_message(request, msg: str, level: str):
    """Helper — redirect to HTTP_REFERER or chart list with a flash msg."""
    if level == "error":
        messages.error(request, msg)
    elif level == "success":
        messages.success(request, msg)
    else:
        messages.info(request, msg)
    referer = request.META.get("HTTP_REFERER")
    if referer:
        return HttpResponseRedirect(referer)
    return redirect("charts:import_list")


# ---------------------------------------------------------------------------
# Songbook sharing (epic #96 sub-ticket c / #137)
# ---------------------------------------------------------------------------


@login_required
def songbook_list(request):
    """Accessible-Songbook list: public + mine + shared-with-me + studio-scoped."""
    from django.db.models import Q

    from apps.practice.models import StudioMember, StudioRole

    from .models import Songbook, SongbookShare, SongbookVisibility

    my_studio_ids = (
        StudioMember.objects
        .filter(user=request.user)
        .exclude(role=StudioRole.BANNED)
        .values_list("studio_id", flat=True)
    )
    shared_ids = (
        SongbookShare.objects
        .filter(recipient=request.user)
        .values_list("songbook_id", flat=True)
    )

    qs = (
        Songbook.objects
        .filter(
            Q(visibility=SongbookVisibility.PUBLIC)
            | Q(owner=request.user)
            | Q(pk__in=shared_ids)
            | Q(
                visibility=SongbookVisibility.STUDIO,
                studio_id__in=my_studio_ids,
            )
        )
        .distinct()
        .order_by("title")
    )

    return render(request, "charts/songbook_list.html", {
        "songbooks": qs,
    })


@login_required
@require_http_methods(["GET", "POST"])
def songbook_share(request, pk: int):
    """Share a Songbook with another user. Owner-only."""
    from django.contrib.auth import get_user_model

    from .models import Songbook, SongbookShare
    from .permissions import is_songbook_owner

    songbook = get_object_or_404(Songbook, pk=pk)
    if not is_songbook_owner(request.user, songbook):
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden("Only the owner may share.")

    User = get_user_model()
    if request.method == "POST":
        recipient_lookup = (request.POST.get("recipient_lookup") or "").strip()
        share_note = (request.POST.get("share_note") or "").strip()

        if not recipient_lookup:
            messages.error(request, "recipient required")
            return redirect("charts:songbook_share", pk=pk)

        recipient = (
            User.objects.filter(email__iexact=recipient_lookup).first()
            or User.objects.filter(username__iexact=recipient_lookup).first()
        )
        if recipient is None:
            messages.error(request, f"no user matches {recipient_lookup!r}")
            return redirect("charts:songbook_share", pk=pk)
        if recipient.pk == request.user.pk:
            messages.error(request, "you can't share with yourself")
            return redirect("charts:songbook_share", pk=pk)

        SongbookShare.objects.get_or_create(
            songbook=songbook, recipient=recipient,
            defaults={"sharer": request.user, "share_note": share_note},
        )
        messages.success(
            request, f"shared with {recipient.username}",
        )
        return redirect("charts:songbook_list")

    return render(request, "charts/songbook_share.html", {
        "songbook": songbook,
    })


@login_required
@require_POST
def songbook_visibility(request, pk: int):
    """Toggle visibility. Owner-only. POST body: visibility=<private|studio|public>,
    studio_slug=<slug> (when visibility=studio)."""
    from .models import Songbook, SongbookVisibility
    from .permissions import is_songbook_owner

    songbook = get_object_or_404(Songbook, pk=pk)
    if not is_songbook_owner(request.user, songbook):
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden("Only the owner may change visibility.")

    visibility = (request.POST.get("visibility") or "").strip()
    valid = {c[0] for c in SongbookVisibility.choices}
    if visibility not in valid:
        messages.error(request, "invalid visibility value")
        return redirect("charts:songbook_list")

    songbook.visibility = visibility
    if visibility == SongbookVisibility.STUDIO:
        from apps.practice.models import Studio

        studio_slug = (request.POST.get("studio_slug") or "").strip()
        if not studio_slug:
            messages.error(request, "studio_slug required for studio scope")
            return redirect("charts:songbook_list")
        studio = Studio.objects.filter(slug=studio_slug).first()
        if studio is None:
            messages.error(request, f"unknown studio {studio_slug!r}")
            return redirect("charts:songbook_list")
        songbook.studio = studio
    else:
        songbook.studio = None
    songbook.save(update_fields=["visibility", "studio"])
    messages.success(request, f"visibility set to {visibility}")
    return redirect("charts:songbook_list")


# ---------------------------------------------------------------------------
# Rule-firing view — show which engine_rules fire across a chart's slices.
# Standalone read-only surface. Recording-side conformance is downstream
# (Phase 2b; #86 + alignment + verdict in a separate view).
# ---------------------------------------------------------------------------


@login_required
def song_rule_fires(request, song_pk: int):
    """Render every engine_rule that fires across the chart's slices.

    The corpus becomes *active per chart*: a chart's chord progression
    is sliced via ``slices_for_song``, then ``fire_all`` returns the
    matching rules per slice. Output is grouped by Section so the
    rendered surface reads in form-order.

    No persistence — re-firing is deterministic and fast enough at v1
    cardinality (768 rules × ~50 chords). When the firing surface
    grows past ~100k checks per page-view, swap to a RuleFire model.
    """
    from collections import OrderedDict

    from apps.engine_rules.firing import fire_all, rule_from_model
    from apps.engine_rules.models import EngineRule
    from apps.engine_rules.slicer import slices_for_song
    from apps.voicings.lookup import documented_chart_voicings
    from .models import Song
    from .permissions import can_access_songbook

    song = get_object_or_404(
        Song.objects.prefetch_related(
            "sections__measures__chord_events",
        ),
        pk=song_pk,
    )
    # Same read policy as Songbooks; the importer keeps access to their own
    # import. 404 rather than 403, so existence does not leak.
    imported_by_user = song.import_run and song.import_run.user_id == request.user.pk
    if song.songbook and not imported_by_user:
        if not can_access_songbook(request.user, song.songbook):
            raise Http404
    elif song.import_run and not imported_by_user and not song.songbook:
        raise Http404

    rule_qs = (
        EngineRule.objects
        .filter(is_active=True)
        .select_related("master", "bundle")
    )
    rule_models = list(rule_qs)
    rule_dicts = [rule_from_model(r) for r in rule_models]
    rule_by_id = {r.pk: r for r in rule_models}
    # Need both the firing-dict view and the model view: firing needs
    # the dict; rendering wants the model's anchor / source_page /
    # source_pdf_filename / applicability_reasons / master.name for
    # the token-shape contract. Map rule_id (slug) → model pk.
    pk_by_rule_id = {r.rule_id: r.pk for r in rule_models}

    # Group: section → list of {slice_summary, fires: [token, ...]}
    sections: OrderedDict[str, dict] = OrderedDict()
    total_fires = 0

    slices = list(slices_for_song(song))
    exact_voicings = documented_chart_voicings(slices)
    for slice_ in slices:
        documented = exact_voicings.get(slice_.target_chord_canonical, [])
        results = fire_all(rule_dicts, slice_)
        tokens = []
        for result in results:
            rule_pk = pk_by_rule_id.get(result.rule_id)
            if rule_pk is None:
                continue
            rule_obj = rule_by_id[rule_pk]
            tokens.append({
                "source": "rule",
                "id": rule_pk,
                "payload": {
                    "rule_id": result.rule_id,
                    "master_id": rule_obj.master.slug if rule_obj.master_id else None,
                    "master_name": rule_obj.master.name if rule_obj.master_id else "(unassigned)",
                    "work_id": rule_obj.work_id,
                    "name": rule_obj.name,
                    "anchor": rule_obj.anchor or None,
                    "source_page": rule_obj.source_page,
                    "source_pdf_filename": rule_obj.source_pdf_filename or None,
                    "chapter_n": None,
                    "section_title": None,
                    "preference": result.preference,
                    "polarity": result.polarity,
                    "quality_binding": list(rule_obj.quality_binding or []),
                    "applicability_reasons": result.applicability_reasons,
                    "falsifier": rule_obj.falsifier or None,
                    "matched_dimensions": result.matched_dimensions,
                    "then_action": result.then_action,
                },
            })
        if not tokens and not documented:
            continue
        total_fires += len(tokens)
        section_label = slice_.section_label or "(unsectioned)"
        section_block = sections.setdefault(section_label, {
            "label": section_label,
            "slices": [],
            "fire_count": 0,
        })
        section_block["slices"].append({
            "target_chord": slice_.target_chord_canonical,
            "chord_quality": slice_.chord_quality,
            "beat_in_measure": slice_.beat_in_measure,
            "tokens": tokens,
            "documented_voicings": documented,
        })
        section_block["fire_count"] += len(tokens)

    return render(request, "charts/song_fires.html", {
        "song": song,
        "sections": sections,
        "total_fires": total_fires,
        "rule_count": len(rule_models),
    })
