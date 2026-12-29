"""Every string on a diagram is dotted, open (○) or muted (×)."""

from __future__ import annotations

from django.test import SimpleTestCase

from apps.voicings.fretboard import render_svg


def _render(**overrides):
    args = {"strings": 6, "fret_number": 3, "visible_frets": 4, "dots": []}
    args.update(overrides)
    return render_svg(**args)


class StringMarkTests(SimpleTestCase):
    def test_unlisted_strings_are_marked_muted(self):
        svg = _render(dots=[{"string": s, "fret": 1} for s in (5, 4, 3, 2)])
        self.assertEqual(svg.count(">×<"), 2)

    def test_open_strings_are_not_muted(self):
        svg = _render(dots=[{"string": 4, "fret": 1}], open_strings=[1], mutes=[6])
        self.assertEqual(svg.count(">×<"), 4)
        self.assertEqual(svg.count('fill="none"'), 1)

    def test_dot_below_the_window_is_still_drawn(self):
        svg = _render(dots=[{"string": 1, "fret": 6}])
        self.assertEqual(svg.count('r="6"'), 1)
