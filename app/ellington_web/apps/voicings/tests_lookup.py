"""Tests for apps.voicings.lookup (#286).

Resolver contract:
- Empty quality_binding → empty queryset
- Matches by chord_quality (case-insensitive)
- voicing_family from then_action prefers matching category
- Ordering: family-match, strings=6 first, fret_number asc
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from django.test import TestCase

from apps.engine_rules.models import EngineRule, EngineRulesBundle
from apps.styles.models import Master
from apps.voicings.lookup import documented_chart_voicings, resolve_voicings_for_rule
from apps.voicings.models import Voicing, VoicingBundle


def _make_engine_bundle() -> EngineRulesBundle:
    return EngineRulesBundle.objects.create(
        bundle_version="0.2.0",
        schema_version="0.2",
        plugin_commit_sha="a" * 40,
        built_at=datetime(2026, 7, 3, tzinfo=timezone.utc),
        total_rules=0,
        manifest={"bundle_version": "0.2.0"},
    )


def _make_rule(bundle, master, *, quality_binding=None, then_action=None):
    return EngineRule.objects.create(
        bundle=bundle, master=master,
        work_id="test-work",
        rule_id=f"r-{Voicing.objects.count()}-{EngineRule.objects.count()}",
        name="test rule", preference=1,
        quality_binding=quality_binding or [],
        applicability_reasons=[],
        when_predicate={},
        then_action=then_action or {},
        is_active=True,
    )


def _make_voicing_bundle() -> VoicingBundle:
    return VoicingBundle.objects.create(
        plugin_commit_sha="b" * 40,
        source_url="https://example.invalid/voicings.json",
        built_at=datetime(2026, 7, 3, tzinfo=timezone.utc),
        total_voicings=0,
        raw_top_level={},
    )


def _make_voicing(
    vbundle,
    *,
    voicing_id="v1",
    chord_quality="maj7",
    category="shell",
    strings=6,
    fret_number=5,
    is_active=True,
    name=None,
):
    return Voicing.objects.create(
        bundle=vbundle,
        voicing_id=voicing_id,
        name=name or f"{chord_quality}-{category}-{voicing_id}",
        chord_quality=chord_quality,
        root="C",
        category=category,
        strings=strings,
        tuning="",
        fret_number=fret_number,
        visible_frets=5,
        dots=[],
        mutes=[],
        open_strings=[],
        is_active=is_active,
    )


class ResolveVoicingsForRuleTests(TestCase):
    def setUp(self):
        self.ebundle = _make_engine_bundle()
        self.master = Master.objects.create(slug="jp", name="Joe Pass")
        self.vbundle = _make_voicing_bundle()

    def test_empty_quality_binding_returns_none(self):
        rule = _make_rule(self.ebundle, self.master, quality_binding=[])
        _make_voicing(self.vbundle, voicing_id="v0")
        self.assertFalse(resolve_voicings_for_rule(rule).exists())

    def test_matches_by_chord_quality(self):
        rule = _make_rule(
            self.ebundle, self.master, quality_binding=["maj7"],
        )
        matched = _make_voicing(
            self.vbundle, voicing_id="v-maj7", chord_quality="maj7",
        )
        _make_voicing(
            self.vbundle, voicing_id="v-min7", chord_quality="min7",
        )
        results = list(resolve_voicings_for_rule(rule))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].pk, matched.pk)

    def test_quality_match_is_case_insensitive(self):
        rule = _make_rule(
            self.ebundle, self.master, quality_binding=["MAJ7"],
        )
        matched = _make_voicing(
            self.vbundle, voicing_id="v-lower", chord_quality="maj7",
        )
        results = list(resolve_voicings_for_rule(rule))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].pk, matched.pk)

    def test_voicing_family_prefers_matching_category(self):
        rule = _make_rule(
            self.ebundle, self.master,
            quality_binding=["dom7"],
            then_action={"voicing_family": "shell"},
        )
        drop2 = _make_voicing(
            self.vbundle, voicing_id="v-drop2",
            chord_quality="dom7", category="drop2",
        )
        shell = _make_voicing(
            self.vbundle, voicing_id="v-shell",
            chord_quality="dom7", category="shell",
        )
        results = list(resolve_voicings_for_rule(rule))
        self.assertEqual(len(results), 2)
        # Shell (family match) sorts first; drop2 second.
        self.assertEqual(results[0].pk, shell.pk)
        self.assertEqual(results[1].pk, drop2.pk)

    def test_orders_6_string_before_7_string(self):
        rule = _make_rule(
            self.ebundle, self.master, quality_binding=["min7"],
        )
        v7 = _make_voicing(
            self.vbundle, voicing_id="v-7str",
            chord_quality="min7", strings=7, fret_number=3,
        )
        v6 = _make_voicing(
            self.vbundle, voicing_id="v-6str",
            chord_quality="min7", strings=6, fret_number=3,
        )
        results = list(resolve_voicings_for_rule(rule))
        self.assertEqual([r.pk for r in results], [v6.pk, v7.pk])

    def test_inactive_voicings_excluded(self):
        rule = _make_rule(
            self.ebundle, self.master, quality_binding=["maj7"],
        )
        _make_voicing(
            self.vbundle, voicing_id="v-inactive",
            chord_quality="maj7", is_active=False,
        )
        self.assertFalse(resolve_voicings_for_rule(rule).exists())

    def test_multiple_qualities_ORed(self):
        rule = _make_rule(
            self.ebundle, self.master,
            quality_binding=["maj7", "min7"],
        )
        v_maj = _make_voicing(
            self.vbundle, voicing_id="v-maj7", chord_quality="maj7",
        )
        v_min = _make_voicing(
            self.vbundle, voicing_id="v-min7", chord_quality="min7",
        )
        _make_voicing(
            self.vbundle, voicing_id="v-dom7", chord_quality="dom7",
        )
        results = list(resolve_voicings_for_rule(rule))
        self.assertEqual(
            {r.pk for r in results}, {v_maj.pk, v_min.pk},
        )


class ExactDocumentedChartVoicingTests(TestCase):
    def test_only_exact_b13b9_rows_and_no_rootless_context_leak(self):
        from apps.engine_rules.firing import Slice, augment

        bundle = _make_voicing_bundle()
        known = _make_voicing(bundle, voicing_id="exact", chord_quality="13b9")
        known.root = "B"
        known.tags = ["documented-source-grip", "exact-root-required"]
        known.save(update_fields=["root", "tags"])
        generic = _make_voicing(bundle, voicing_id="generic", chord_quality="13b9")
        symbols = ("B13b9", "B13(b9)", "B13#9", "B13", "B7b9", "B7", "C13b9")
        slices = [augment(Slice(target_chord_canonical=s)) for s in symbols]
        with self.assertNumQueries(1):
            matches = documented_chart_voicings(slices)
        self.assertEqual(
            {symbol: rows for symbol, rows in matches.items() if rows},
            {"B13b9": [known], "B13(b9)": [known]},
        )
        rule = SimpleNamespace(quality_binding=["13b9"], then_action={})
        self.assertEqual(list(resolve_voicings_for_rule(rule)), [generic])

    def test_lesson_shapes_need_exact_symbol_and_list_exercises_last(self):
        from apps.engine_rules.firing import Slice, augment

        bundle = _make_voicing_bundle()

        def add(voicing_id, *extra):
            row = _make_voicing(bundle, voicing_id=voicing_id, chord_quality="min7")
            row.root = "D"
            row.tags = ["documented-source-grip", "exact-root-required", *extra]
            row.save(update_fields=["root", "tags"])
            return row

        less_used = add("0-less-used", "less-used-inversion")
        exercise = add("a-exercise", "exercise-example-not-a-favorite")
        lesson = add("b-lesson")
        add("c-unchecked", "needs-human-fingering-check")
        symbols = ("Dm7", "Dmin7", "Dm7b5", "Dm7/G", "D7", "Em7")
        matches = documented_chart_voicings(
            [augment(Slice(target_chord_canonical=s)) for s in symbols]
        )
        self.assertEqual(matches["Dm7"], [lesson, exercise, less_used])
        self.assertEqual(matches["Dmin7"], [lesson, exercise, less_used])
        for symbol in ("Dm7b5", "Dm7/G", "D7", "Em7"):
            self.assertFalse(matches.get(symbol))


class SharedQualityVocabularyTests(TestCase):
    def test_rule_spellings_find_catalog_spellings(self):
        bundle = _make_voicing_bundle()
        alt = _make_voicing(bundle, voicing_id="alt", chord_quality="dom7alt")
        minmaj = _make_voicing(bundle, voicing_id="mm", chord_quality="min-maj7")
        dim7 = _make_voicing(bundle, voicing_id="dim", chord_quality="dim7")
        _make_voicing(bundle, voicing_id="dom9", chord_quality="dom9")

        def found(token):
            rule = SimpleNamespace(quality_binding=[token], then_action={})
            return list(resolve_voicings_for_rule(rule))

        self.assertEqual(found("alt7"), [alt])
        self.assertEqual(found("minMaj7"), [minmaj])
        self.assertEqual(found("dim"), [dim7])
        self.assertEqual(found("dom7"), [])

    def test_every_parser_quality_is_in_the_vocabulary(self):
        from apps.engine_rules.firing import _QUALITY_PATTERNS
        from apps.voicings.lookup import _VOCABULARY

        known = {q for names in _VOCABULARY["families"].values() for q in names}
        self.assertEqual(sorted({q for _, q in _QUALITY_PATTERNS} - known), [])
