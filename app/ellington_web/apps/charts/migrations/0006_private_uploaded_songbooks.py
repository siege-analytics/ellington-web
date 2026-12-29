"""Make songbooks that came from PDF uploads private.

Uploads used to create public books. Books with an owner just change
visibility. An older ownerless book whose songs all came from one user's
uploads is given to that user, so they can still open and share it. The shared
"omr-imports" book is never handed to anyone. Song rows are not touched.
"""

from django.db import migrations


def make_private(apps, schema_editor):
    Songbook = apps.get_model("charts", "Songbook")
    uploaded = Songbook.objects.filter(chart_imports__isnull=False).distinct()
    for book in list(uploaded):
        if book.owner_id is None:
            songs = book.songs.all()
            uploaders = set(songs.values_list("import_run__user_id", flat=True))
            if book.slug == "omr-imports" or len(uploaders) != 1 or None in uploaders:
                # Mixed or seeded content: uploaded songs in it are still
                # limited to their uploader by visible_songs().
                continue
            book.owner_id = uploaders.pop()
        if book.visibility == "public":
            book.visibility = "private"
        book.save(update_fields=["owner", "visibility"])


class Migration(migrations.Migration):

    dependencies = [
        ("charts", "0005_songbook_owner_songbook_studio_songbook_visibility_and_more"),
    ]

    operations = [migrations.RunPython(make_private, migrations.RunPython.noop)]
