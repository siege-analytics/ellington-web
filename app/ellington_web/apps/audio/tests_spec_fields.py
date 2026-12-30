"""Every §10 contract field is named in the firing spec (#260).

The spec is a vendored copy of the plugin's
plugin/docs/engine-rules-firing-spec.md; refresh it when the spec changes.
"""

import dataclasses
import re
from pathlib import Path

from django.test import SimpleTestCase

from apps.audio import contract

SPEC = Path(__file__).parent / "fixtures" / "engine-rules-firing-spec.md"
# Reserved for v2; §10.5 names these classes but not their fields.
RESERVED = {"VoicingMatchEvidence", "RhythmAttackEvidence"}


class SpecFieldNameTests(SimpleTestCase):
    def test_contract_fields_appear_in_section_10(self):
        text = SPEC.read_text(encoding="utf-8")
        section = text[text.index("## §10"):text.index("## Version history")]
        checked = 0
        for name, value in vars(contract).items():
            if not dataclasses.is_dataclass(value) or name in RESERVED:
                continue
            for item in dataclasses.fields(value):
                checked += 1
                with self.subTest(contract=name, field=item.name):
                    self.assertRegex(section, rf"\b{re.escape(item.name)}\b")
        self.assertGreater(checked, 20)
