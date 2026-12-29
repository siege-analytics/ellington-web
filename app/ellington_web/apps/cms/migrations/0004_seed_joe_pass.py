"""Data migration: seed a MasterProfilePage for Joe Pass (#198).

Creates a MastersIndexPage under the root, then a MasterProfilePage
linked to the Master with slug ``joe-pass``. The Master row itself
is seeded by the plugin catalog sync — if it doesn't exist yet, this
migration creates a placeholder so the page can link.

Idempotent: safe to re-run.

Migrations get historical models, which have the database fields but not
Wagtail's / treebeard's tree methods (``add_child``). The tree columns are
therefore set here directly, the same way Wagtail's own data migrations do.
"""

from django.db import migrations

# treebeard MP_Node path encoding as used by wagtailcore.Page.
PATH_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
PATH_STEP = 4


def _next_child_path(Page, parent):
    last = (
        Page.objects.filter(depth=parent.depth + 1, path__startswith=parent.path)
        .order_by("-path")
        .values_list("path", flat=True)
        .first()
    )
    number = int(last[-PATH_STEP:], 36) + 1 if last else 1
    step = ""
    while number:
        number, digit = divmod(number, len(PATH_ALPHABET))
        step = PATH_ALPHABET[digit] + step
    return parent.path + step.rjust(PATH_STEP, "0")


def _add_child(apps, parent, model, **fields):
    Page = apps.get_model("wagtailcore", "Page")
    ContentType = apps.get_model("contenttypes", "ContentType")
    content_type, _ = ContentType.objects.get_or_create(
        app_label="cms", model=model._meta.model_name,
    )
    page = model.objects.create(
        path=_next_child_path(Page, parent),
        depth=parent.depth + 1,
        numchild=0,
        url_path=f"{parent.url_path}{fields['slug']}/",
        content_type=content_type,
        locale_id=parent.locale_id,
        draft_title=fields["title"],
        live=True,
        has_unpublished_changes=False,
        **fields,
    )
    parent.numchild += 1
    Page.objects.filter(pk=parent.pk).update(numchild=parent.numchild)
    return page


def seed_joe_pass_profile(apps, schema_editor):
    Master = apps.get_model("styles", "Master")
    Page = apps.get_model("wagtailcore", "Page")
    MastersIndexPage = apps.get_model("cms", "MastersIndexPage")
    MasterProfilePage = apps.get_model("cms", "MasterProfilePage")

    # Ensure a Joe Pass Master row exists. The plugin sync replaces
    # placeholder=True rows with real data once it runs; the page link
    # survives the upgrade.
    master, _ = Master.objects.get_or_create(
        slug="joe-pass",
        defaults={
            "name": "Joe Pass",
            "summary": "Solo jazz guitar chord-melody. Virtuosity in"
                       " self-accompaniment. Canon: Virtuoso, Chops, "
                       "I Remember Charlie Parker.",
            "is_placeholder": True,
            "extra": {},
        },
    )

    # Find or create the Masters index under the root page.
    root = Page.objects.filter(depth=1).first()
    if root is None:
        # No root page yet — Wagtail's initial migration usually creates
        # this. If missing, bail rather than fabricate a tree.
        return

    index = MastersIndexPage.objects.filter(slug="masters").first()
    if index is None:
        index = _add_child(
            apps, root, MastersIndexPage,
            title="Masters",
            slug="masters",
            intro="<p>Pedagogical biographies of the canonical players.</p>",
        )

    if MasterProfilePage.objects.filter(slug="joe-pass").exists():
        return

    _add_child(
        apps, index, MasterProfilePage,
        title="Joe Pass",
        slug="joe-pass",
        master=master,
        intro="Solo jazz guitar's chord-melody benchmark.",
        body=[
            ("paragraph",
             "<p>Joe Pass (1929–1994) defined what a single guitarist "
             "could do alone with standards. His work with Oscar "
             "Peterson and Ella Fitzgerald rewards close listening; "
             "his solo records on Pablo (<em>Virtuoso</em>, "
             "<em>Chops</em>) are the source-of-truth for chord-melody "
             "voice-leading at this register.</p>"),
        ],
    )


def remove_joe_pass_profile(apps, schema_editor):
    Page = apps.get_model("wagtailcore", "Page")
    MasterProfilePage = apps.get_model("cms", "MasterProfilePage")
    MastersIndexPage = apps.get_model("cms", "MastersIndexPage")
    for model, slug in ((MasterProfilePage, "joe-pass"), (MastersIndexPage, "masters")):
        page = model.objects.filter(slug=slug).first()
        if page is None:
            continue
        parent = Page.objects.filter(
            depth=page.depth - 1, path=page.path[:-PATH_STEP],
        ).first()
        page.delete()
        if parent is not None:
            Page.objects.filter(pk=parent.pk).update(numchild=max(parent.numchild - 1, 0))


class Migration(migrations.Migration):

    dependencies = [
        ("cms", "0003_masters_index_and_profile"),
        # The historical models must match the current wagtailcore tables.
        ("wagtailcore", "0094_alter_page_locale"),
    ]

    operations = [
        migrations.RunPython(
            seed_joe_pass_profile,
            reverse_code=remove_joe_pass_profile,
        ),
    ]
