"""The v0.1 pipeline measures neither chord tones nor drift, so it grades neither."""

from types import SimpleNamespace

import numpy as np
from django.test import SimpleTestCase

from apps.audio.analyze import _build_slice_observation
from apps.audio.comparator import compare_slice


def _rule(then, polarity="positive"):
    return SimpleNamespace(rule_id="r", polarity=polarity, then_action=then)


class UnmeasuredTests(SimpleTestCase):
    def test_pipeline_observation_is_never_graded(self):
        trace = SimpleNamespace(
            times=np.array([0.0, 0.5]),
            voicing_flag=np.array([True, True]),
            frequencies=np.array([440.0, 440.0]),
        )
        obs = _build_slice_observation(
            slice_spec={"slice_id": "s1"}, pitch_trace=trace,
            alignment_confidence=1.0,
        )
        self.assertEqual(obs.observation_confidence, 1.0)
        verdicts = compare_slice(
            [
                _rule({"chord_quality": "maj7"}),
                _rule({"chord_quality": "maj7"}, "avoid"),
                _rule({"max_scale_drift_semitones": 0.5}),
            ],
            obs,
        )
        self.assertEqual([v.verdict for v in verdicts], ["neutral"] * 3)
        self.assertEqual([v.evidence.type for v in verdicts], ["deferred"] * 3)
