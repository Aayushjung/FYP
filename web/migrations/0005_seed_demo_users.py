from django.contrib.auth.hashers import make_password
from django.db import migrations


SEED_USERS = [
    {
        "username": "admin",
        "email": "admin@example.com",
        "password": "admin",
        "first_name": "Admin",
        "last_name": "User",
        "is_staff": True,
        "is_superuser": True,
        "is_active": True,
        "travel_style": "",
    },
    {
        "username": "user",
        "email": "user@example.com",
        "password": "user",
        "first_name": "Regular",
        "last_name": "User",
        "is_staff": False,
        "is_superuser": False,
        "is_active": True,
        "travel_style": "standard",
    },
]


def seed_demo_users(apps, schema_editor):
    User = apps.get_model("auth", "User")
    UserProfile = apps.get_model("web", "UserProfile")

    for seed_user in SEED_USERS:
        user, _ = User.objects.update_or_create(
            username=seed_user["username"],
            defaults={
                "email": seed_user["email"],
                "first_name": seed_user["first_name"],
                "last_name": seed_user["last_name"],
                "is_staff": seed_user["is_staff"],
                "is_superuser": seed_user["is_superuser"],
                "is_active": seed_user["is_active"],
                "password": make_password(seed_user["password"]),
            },
        )

        UserProfile.objects.update_or_create(
            user=user,
            defaults={"travel_style": seed_user["travel_style"]},
        )


def remove_demo_users(apps, schema_editor):
    User = apps.get_model("auth", "User")
    usernames = [seed_user["username"] for seed_user in SEED_USERS]
    User.objects.filter(username__in=usernames).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("web", "0004_transportoption_tripplan"),
    ]

    operations = [
        migrations.RunPython(seed_demo_users, remove_demo_users),
    ]
