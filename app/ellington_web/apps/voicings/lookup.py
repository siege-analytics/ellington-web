"""Voicing lookup — best-effort match from EngineRule to Voicing rows (#286).

The rule_review UI needs to render fretboard diagrams inside the
pedagogue confirmation form so pedagogues can actually see what
they're confirming. This module owns the matching logic between
an EngineRule and the candidate Voicing rows that could be the
"voicing recommendation" the rule is talking about.

Match strategy is deliberately broad-to-narrow:

1. Filter by chord quality — the rule's ``quality_binding`` (a list
   like ``["dom7", "dom7b9"]``) intersects ``Voicing.chord_quality``.
2. If ``then_action.voicing_family`` is present, prefer voicings
   whose ``category`` matches (voicing_family maps to category).
3. Order results 6-string first (standard guitar), lower fret_number
   first (open positions are easier for a pedagogue to eyeball).

Falls back to ``Voicing.objects.none()`` when the rule carries no
quality binding — we prefer a clean empty state to a false match.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from django.db.models import Case, IntegerField, Q, QuerySet, When

from apps.engine_rules.firing import normalize_chord_symbol
from apps.voicings.models import Voicing

if TYPE_CHECKING:
    from apps.engine_rules.models import EngineRule


# Synced copy of the plugin's plugin/data/chord-qualities.json (plugin#659).
# Edit it there, not here.
_VOCABULARY = json.loads(
    (Path(__file__).parent / "chord_qualities.json").read_text(encoding="utf-8")
)
# Family tokens that only exist as families. "dom7" is also a chord quality of
# its own, so a dom7 rule keeps matching plain dominant sevenths only.
_EXPANDABLE_FAMILIES = ("maj", "min", "dim", "aug")


def quality_spellings(token: str) -> set[str]:
    """Every catalog spelling a rule's quality token should match."""
    aliases = _VOCABULARY["aliases"]
    canonical = next(
        (name for name, spellings in aliases.items() if token in spellings), token
    )
    names = {canonical}
    if canonical in _EXPANDABLE_FAMILIES:
        names.update(_VOCABULARY["families"][canonical])
    for name in list(names):
        names.update(aliases.get(name, ()))
    return names


def resolve_voicings_for_rule(rule: "EngineRule") -> QuerySet[Voicing]:
    """Return candidate voicings for one rule, best-match first.

    Contract:
    - Empty ``quality_binding`` → empty queryset.
    - Multiple qualities on rule → OR'd match against Voicing.
    - ``then_action.voicing_family`` (if present) is a category hint,
      not a hard filter — voicings with matching category sort first.
    - Order: category-match desc, strings=6 first, fret_number asc,
      voicing_id ascending as stable tiebreaker.
    """
    qualities = list(rule.quality_binding or [])
    if not qualities:
        return Voicing.objects.none()

    # Case-insensitive quality match — plugin schema is free-text
    # so we normalize both sides.
    quality_filter = Q()
    for token in qualities:
        for spelling in quality_spellings(token):
            quality_filter |= Q(chord_quality__iexact=spelling)

    qs = Voicing.objects.filter(quality_filter, is_active=True).exclude(
        tags__contains=["exact-root-required"]
    )

    then_action = rule.then_action or {}
    family = then_action.get("voicing_family") or then_action.get(
        "voicing_category"
    ) or then_action.get("voicing_shape")

    if family:
        # Boost matching-category rows to the top; do NOT filter them
        # out — a rule that names family "shell" may still be
        # correctly confirmed against a "drop2" voicing if the
        # pedagogue disagrees with the family classification.
        qs = qs.annotate(
            _family_match=Case(
                When(category__iexact=family, then=0),
                default=1,
                output_field=IntegerField(),
            )
        ).order_by("_family_match", "-strings", "fret_number", "voicing_id")
        # ``-strings`` sorts 7 before 6; we want 6 first (standard
        # guitar). Fix with an explicit annotation.
        qs = qs.annotate(
            _strings_match=Case(
                When(strings=6, then=0),
                default=1,
                output_field=IntegerField(),
            )
        ).order_by(
            "_family_match", "_strings_match", "fret_number", "voicing_id",
        )
    else:
        qs = qs.annotate(
            _strings_match=Case(
                When(strings=6, then=0),
                default=1,
                output_field=IntegerField(),
            )
        ).order_by("_strings_match", "fret_number", "voicing_id")

    return qs


# Full-symbol spellings per quality. Anything not listed (slash chords, added
# alterations, unlisted shorthand) attaches no documented shape.
_EXACT_SUFFIXES = {
    "maj": ("",),
    "min": ("m", "min"),
    "maj6": ("6",),
    "min6": ("m6", "min6"),
    "maj7": ("maj7",),
    "maj9": ("maj9",),
    "add9": ("add9",),
    "min7": ("m7", "min7"),
    "min9": ("m9", "min9"),
    "min11": ("m11", "min11"),
    "min7b5": ("m7b5", "min7b5", "m7(b5)", "ø", "ø7"),
    "dim7": ("dim7", "°7"),
    "dom7": ("7",),
    "dom9": ("9",),
    "dom11": ("11",),
    "dom13": ("13",),
    "13b9": ("13b9", "13(b9)"),
    "7sharp5b9": ("7#5b9", "7(#5b9)", "7(#5,b9)", "7#5(b9)", "7b9#5", "7b9(#5)", "7(b9#5)"),
}
_QUALITY_BY_SUFFIX = {
    suffix: quality for quality, suffixes in _EXACT_SUFFIXES.items() for suffix in suffixes
}
_ROOT_AND_SUFFIX = re.compile(r"([A-G][#b]?)(.*)")
_SLASH_BASS = re.compile(r"/[A-G][#b♭♯]?$")


def documented_chart_voicings(slices):
    """One batch query for documented, untransposed lesson shapes for chart chords.

    Matches the written root spelling and the full quality suffix only. Returns
    ``{symbol: [Voicing, ...]}``, lesson shapes before inversion exercises,
    and less-used inversions last.
    Each row gets ``is_exercise`` set for the template.
    """
    wanted = {}
    for slice_ in slices:
        symbol = slice_.target_chord_canonical
        # "B-7b5" reads as "Bm7b5". A slash chord still matches nothing.
        written = symbol or ""
        if not _SLASH_BASS.search(written):
            written = normalize_chord_symbol(written)
        match = _ROOT_AND_SUFFIX.fullmatch(written)
        if match and match[2] in _QUALITY_BY_SUFFIX:
            wanted[symbol] = (match[1], _QUALITY_BY_SUFFIX[match[2]])
    if not wanted:
        return {}

    rows_by_key = {}
    for row in Voicing.objects.filter(
        is_active=True,
        root__in={root for root, _ in wanted.values()},
        chord_quality__in={quality for _, quality in wanted.values()},
        tags__contains=["documented-source-grip", "exact-root-required"],
    ).exclude(tags__contains=["needs-human-fingering-check"]).order_by("voicing_id"):
        row.is_exercise = "exercise-example-not-a-favorite" in row.tags
        rows_by_key.setdefault((row.root, row.chord_quality), []).append(row)
    for rows in rows_by_key.values():
        # Inversions the source says are used much less go last.
        rows.sort(key=lambda r: ("less-used-inversion" in r.tags, r.is_exercise))
    return {symbol: rows_by_key.get(key, []) for symbol, key in wanted.items()}


__all__ = ["documented_chart_voicings", "resolve_voicings_for_rule"]
