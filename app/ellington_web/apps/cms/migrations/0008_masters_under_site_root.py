"""Move the Masters pages under the site root so /masters/ is served.

0004 created them beside the site's home page (directly under the tree root),
where Wagtail cannot route to them. Historical models have no tree methods, so
the tree columns are updated directly.
"""

from django.db import migrations

PATH_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
PATH_STEP = 4


def _step(number):
    step = ""
    while number:
        number, digit = divmod(number, len(PATH_ALPHABET))
        step = PATH_ALPHABET[digit] + step
    return step.rjust(PATH_STEP, "0")


def move_masters(apps, schema_editor):
    Page = apps.get_model("wagtailcore", "Page")
    Site = apps.get_model("wagtailcore", "Site")
    site = Site.objects.filter(is_default_site=True).first()
    index = Page.objects.filter(slug="masters", depth=2).first()
    if site is None or index is None:
        return
    home = Page.objects.get(pk=site.root_page_id)
    if home.pk == index.pk or home.depth != 2:
        return

    last = (
        Page.objects.filter(depth=home.depth + 1, path__startswith=home.path)
        .order_by("-path")
        .values_list("path", flat=True)
        .first()
    )
    number = int(last[-PATH_STEP:], 36) + 1 if last else 1
    new_path = home.path + _step(number)

    for page in list(Page.objects.filter(path__startswith=index.path)):
        Page.objects.filter(pk=page.pk).update(
            path=new_path + page.path[len(index.path):],
            depth=page.depth + 1,
            url_path=home.url_path + page.url_path.lstrip("/"),
        )

    Page.objects.filter(pk=home.pk).update(numchild=home.numchild + 1)
    root = Page.objects.get(depth=1, path=index.path[:PATH_STEP])
    Page.objects.filter(pk=root.pk).update(numchild=root.numchild - 1)


class Migration(migrations.Migration):

    dependencies = [
        ("cms", "0007_merge_leaves"),
    ]

    operations = [
        migrations.RunPython(move_masters, reverse_code=migrations.RunPython.noop),
    ]
