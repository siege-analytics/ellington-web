"""harmonic.context inference matches the plugin's parity fixture (spec §3.1)."""

import json
from pathlib import Path

from django.test import SimpleTestCase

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
