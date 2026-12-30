"""harmonic.context inference matches the plugin's parity fixture (spec §3.1)."""

import json
from pathlib import Path

from django.test import SimpleTestCase

from apps.engine_rules.alignment import _root_of
from apps.engine_rules.firing import Slice, augment

FIXTURE = Path(__file__).parent / "harmonic_context_fixture.json"


class HarmonicContextTests(SimpleTestCase):
    def test_parity_fixture(self):
        for case in json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]:
            slice_ = augment(Slice(
                target_chord_canonical=case["chord"],
                next_chord_canonical=case["next"],
                key=case["key"] or None,
            ))
            with self.subTest(**case):
                self.assertEqual(slice_.harmonic_context, case["harmonic_context"])

    def test_an_explicit_position_wins(self):
        slice_ = augment(Slice(
            target_chord_canonical="G7", key="C", progression_position="I",
        ))
        self.assertEqual(slice_.harmonic_context, "tonic")

    def test_minor_key_spellings(self):
        for key in ("Gm", "G-", "Gmi", "Gmin", "G minor"):
            with self.subTest(key=key):
                slice_ = augment(Slice(target_chord_canonical="D7", key=key))
                self.assertEqual(slice_.harmonic_context, "dominant_function")
                self.assertEqual(slice_.scale_context, "G_minor")
                tonic = augment(Slice(target_chord_canonical="G-6", key=key))
                self.assertEqual(tonic.harmonic_context, "tonic")

    def test_shorthand_chords_are_not_read_as_dominants(self):
        for symbol, quality in (
            ("C-7", "min7"), ("A-7b5", "min7b5"), ("Ah7", "min7b5"),
            ("Gmi7", "min7"), ("C-7/Bb", "min7"),
            ("Aø7/G", "min7b5"), ("A∅7", "min7b5"), ("Aø", "min7b5"),
            ("A-7(b5)/D", "min7b5"), ("Cm7(b5)", "min7b5"), ("C^7", "maj7"),
            ("CΔ9", "maj9"), ("C-^7", "minMaj7"), ("Bo7", "dim7"),
            ("C7", "dom7"), ("C6/9", "maj69"),
        ):
            with self.subTest(symbol=symbol):
                self.assertEqual(augment(Slice(target_chord_canonical=symbol)).chord_quality, quality)

    def test_accidental_spellings_share_a_root(self):
        self.assertEqual(_root_of("B♭maj7"), _root_of("Bbmaj7"))
        self.assertEqual(_root_of("F♯-7"), _root_of("F#m7"))
