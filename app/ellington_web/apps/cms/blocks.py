"""StreamField blocks that point into the Django corpus (#200, #202).

A block stores only a key. The rule or voicing is looked up when the page
renders, so nothing is copied into page content. The corpus pages are for
signed-in users, so anonymous readers of a CMS page get a sign-in note
instead of the corpus text.
"""

from __future__ import annotations

from django.utils.safestring import mark_safe
from wagtail import blocks

from apps.engine_rules.models import EngineRule
from apps.voicings.fretboard import render_svg
from apps.voicings.models import Voicing


def _rule_key(master_slug: str, work_id: str, rule_id: str) -> str:
    # rule_id alone is only unique within one master's work.
    return f"{master_slug}/{work_id}/{rule_id}"


def engine_rule_choices() -> list[tuple[str, str]]:
    rows = (
        EngineRule.objects.filter(is_active=True)
        .order_by("master__slug", "work_id", "rule_id")
        .values_list("master__slug", "work_id", "rule_id", "name")
    )
    return [
        (_rule_key(m, w, r), f"{m} · {w} · {name}") for m, w, r, name in rows
    ]


def voicing_choices() -> list[tuple[str, str]]:
    rows = (
        Voicing.objects.filter(is_active=True)
        .order_by("chord_quality", "name", "voicing_id")
        .values_list("voicing_id", "chord_quality", "name")
    )
    return [(vid, f"{quality} · {name} ({vid})") for vid, quality, name in rows]


class _CorpusReferenceBlock(blocks.ChoiceBlock):
    def get_context(self, value, parent_context=None):
        context = super().get_context(value, parent_context=parent_context)
        request = (parent_context or {}).get("request")
        user = getattr(request, "user", None)
        context["signed_in"] = bool(user and user.is_authenticated)
        if context["signed_in"]:
            context.update(self.lookup(value))
        return context


class EngineRuleReferenceBlock(_CorpusReferenceBlock):
    def __init__(self, **kwargs):
        kwargs.setdefault("choices", engine_rule_choices)
        super().__init__(**kwargs)

    def lookup(self, value: str) -> dict:
        # Imported here: rule_review.views pulls in forms and services that
        # must not load while models are still being set up.
        from apps.rule_review.views import _rule_to_token

        parts = (value or "").split("/", 2)
        if len(parts) != 3:
            return {"token": None}
        rule = (
            EngineRule.objects.filter(
                is_active=True,
                master__slug=parts[0],
                work_id=parts[1],
                rule_id=parts[2],
            )
            .select_related("master")
            .order_by("-pk")
            .first()
        )
        return {"token": _rule_to_token(rule) if rule else None}

    class Meta:
        icon = "list-ul"
        label = "Engine rule"
        template = "cms/engine_rule_reference_block.html"


class VoicingReferenceBlock(_CorpusReferenceBlock):
    def __init__(self, **kwargs):
        kwargs.setdefault("choices", voicing_choices)
        super().__init__(**kwargs)

    def lookup(self, value: str) -> dict:
        voicing = (
            Voicing.objects.filter(is_active=True, voicing_id=value)
            .order_by("-pk")
            .first()
        )
        if voicing is None:
            return {"voicing": None}
        svg = render_svg(
            strings=voicing.strings,
            fret_number=voicing.fret_number,
            visible_frets=voicing.visible_frets,
            dots=voicing.dots,
            mutes=voicing.mutes,
            open_strings=voicing.open_strings,
        )
        return {"voicing": voicing, "svg": mark_safe(svg)}

    class Meta:
        icon = "image"
        label = "Voicing diagram"
        template = "cms/voicing_reference_block.html"
