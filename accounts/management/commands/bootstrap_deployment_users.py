import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Safely create the initial SUPERADMIN and ADMIN accounts."

    ACCOUNTS = (
        ("superadmin", "SUPERADMIN", "BOOTSTRAP_SUPERADMIN_PASSWORD", True),
        ("admin", "ADMIN", "BOOTSTRAP_ADMIN_PASSWORD", False),
    )

    def handle(self, *args, **options):
        User = get_user_model()
        prepared = []

        for username, role, env_name, is_superuser in self.ACCOUNTS:
            password = os.environ.get(env_name)

            if not password or len(password) < 12:
                raise CommandError(
                    f"{env_name} must be set and contain at least 12 characters."
                )

            prepared.append((username, role, password, is_superuser))

        with transaction.atomic():
            for username, role, password, is_superuser in prepared:
                user = User.objects.filter(username=username).first()

                if user:
                    if user.role != role:
                        raise CommandError(
                            f"{username} exists with role {user.role}; "
                            "no accounts were changed."
                        )

                    self.stdout.write(
                        self.style.WARNING(
                            f"{username}: already exists; unchanged."
                        )
                    )
                    continue

                user = User.objects.create_user(
                    username=username,
                    password=password,
                    role=role,
                    is_active=True,
                    is_staff=is_superuser,
                    is_superuser=is_superuser,
                )

                self.stdout.write(
                    self.style.SUCCESS(f"{user.username}: created.")
                )

        self.stdout.write(
            self.style.SUCCESS("Account bootstrap completed.")
        )
