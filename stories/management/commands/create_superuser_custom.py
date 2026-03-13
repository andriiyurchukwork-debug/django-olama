"""
Management command to create superuser.
Usage:
    python manage.py create_superuser_custom
    python manage.py create_superuser_custom --username admin --email admin@example.com --password secret

Or via environment variables:
    DJANGO_SUPERUSER_USERNAME=admin DJANGO_SUPERUSER_EMAIL=admin@example.com DJANGO_SUPERUSER_PASSWORD=secret python manage.py create_superuser_custom
"""
import os
from argparse import ArgumentParser
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User


class Command(BaseCommand):
    help = 'Creates superuser (interactive or via args/env)'

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument('--username', default=os.environ.get('DJANGO_SUPERUSER_USERNAME'))
        parser.add_argument('--email', default=os.environ.get('DJANGO_SUPERUSER_EMAIL', ''))
        parser.add_argument('--password', default=os.environ.get('DJANGO_SUPERUSER_PASSWORD'))

    def handle(self, *args: object, **options: object) -> None:
        username = options['username']
        email = options['email'] or f'{username}@example.com'
        password = options['password']

        if not username:
            username = input('Username: ')
        if not password:
            from getpass import getpass
            password = getpass('Password: ')
            password2 = getpass('Password (again): ')
            if password != password2:
                self.stderr.write(self.style.ERROR('Passwords do not match.'))
                return

        if User.objects.filter(username=username).exists():
            self.stdout.write(self.style.WARNING(f'User "{username}" already exists.'))
            return

        User.objects.create_superuser(username=username, email=email, password=password)
        self.stdout.write(self.style.SUCCESS(f'Superuser "{username}" created successfully.'))
