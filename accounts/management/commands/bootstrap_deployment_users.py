import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Create the initial ADMIN and SUPERADMIN deployment accounts."

    def handle(self, *args, **options):
        User = get_user_model()

        credentials = [
            ("admin", "ADMIN", "BOOTSTRAP_ADMIN_PASSWORD"),
            ("superadmin", "SUPERADMIN", "BOOTSTRAP_SUPERADMIN_PASSWORD"),
        ]

        passwords = {}

        for username, role, env_name in credentials:
            password = os.environ.get(env_name)
            if not password:
                raise CommandError(
                    f"Required environment variable is missing: {env_name}"
                )
            if len(password) < 12:
                raise CommandError(
                    f"{env_name} must contain at least 12 characters."
                )
            passwords[username] = password

        with transaction.atomic():
            for username, role, env_name in credentials:
                user = User.objects.filter(username=username).first()

                if user:
                    if (
                        user.role != role
                        or not user.is_superuser
                        or not user.is_staff
                        or not user.is_active
                    ):
                        raise CommandError(
                            f"Existing account '{username}' has unexpected "
                            "permissions. No account was changed."
                        )

                    self.stdout.write(
                        self.style.WARNING(
                            f"{username}: already exists; left unchanged."
                        )
                    )
                    continue

                user = User.objects.create_superuser(
                    username=username,
                    email="",
                    password=passwords[username],
                )
                user.role = role
                user.is_staff = True
                user.is_superuser = True
                user.is_active = True
                user.save(
                    update_fields=[
                        "role",
                        "is_staff",
                        "is_superuser",
                        "is_active",
                    ]
                )

                self.stdout.write(
                    self.style.SUCCESS(f"{username}: created successfully.")
                )

        self.stdout.write(
            self.style.SUCCESS("Deployment account bootstrap completed.")
        )
