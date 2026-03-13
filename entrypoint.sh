#!/bin/bash
set -e

echo "Waiting for database..."
until python manage.py migrate --noinput 2>/dev/null; do
    echo "Retrying in 2s..."
    sleep 2
done
echo "Migrations done."

echo "Creating superuser admin/admin..."
python manage.py create_superuser_custom --username admin --password admin 2>/dev/null || true

if [ $# -gt 0 ]; then
  exec "$@"
else
  exec python manage.py runserver 0.0.0.0:8000
fi
