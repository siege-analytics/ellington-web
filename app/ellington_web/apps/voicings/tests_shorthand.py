"""Lead-sheet shorthand finds the same documented shapes as the full spelling."""

from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from apps.voicings import lookup


class ShorthandLookupTests(SimpleTestCase):
    def _lookup(self, *symbols):
        row = SimpleNamespace(root="B", chord_quality="min7b5", tags=[])
        with mock.patch.object(lookup.Voicing, "objects") as objects:
            query = objects.filter.return_value.exclude.return_value
            query.order_by.return_value = [row]
            return lookup.documented_chart_voicings(
                [SimpleNamespace(target_chord_canonical=s) for s in symbols]
            ), row

    def test_shorthand_matches_like_the_full_symbol(self):
        symbols = ("Bm7b5", "B-7b5", "Bh7", "Bø7", "B-7(b5)")
        found, row = self._lookup(*symbols)
        self.assertEqual(found, {symbol: [row] for symbol in symbols})

    def test_slash_chords_still_match_nothing(self):
        found, _ = self._lookup("B-7b5/F")
        self.assertEqual(found, {})
