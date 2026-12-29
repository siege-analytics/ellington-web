"""Repair the Pedagogue group.

0002 skipped any permission that did not exist yet when it ran, and the
signal that keeps group membership in step with ``is_pedagogue`` was never
imported. Grant the permissions and add the existing pedagogues.
"""

from django.db import migrations

PERMISSIONS = [
    ("wagtailadmin", "admin", "access_admin", "Can access Wagtail admin"),
    ("wagtailimages", "image", "add_image", "Can add image"),
    ("wagtailimages", "image", "change_image", "Can change image"),
    ("wagtaildocs", "document", "add_document", "Can add document"),
    ("wagtaildocs", "document", "change_document", "Can change document"),
]


def repair(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")
    UserProfile = apps.get_model("core", "UserProfile")

    group, _ = Group.objects.get_or_create(name="Pedagogue")
    for app_label, model, codename, name in PERMISSIONS:
        content_type, _ = ContentType.objects.get_or_create(
            app_label=app_label, model=model,
        )
        permission, _ = Permission.objects.get_or_create(
            content_type=content_type, codename=codename, defaults={"name": name},
        )
        group.permissions.add(permission)

    for profile in UserProfile.objects.filter(is_pedagogue=True):
        profile.user.groups.add(group)


class Migration(migrations.Migration):

    dependencies = [
        ("cms", "0008_masters_under_site_root"),
        ("wagtailadmin", "0001_create_admin_access_permissions"),
        ("wagtaildocs", "0001_initial"),
        ("wagtailimages", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(repair, reverse_code=migrations.RunPython.noop),
    ]
