FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libharfbuzz-subset0 \
    shared-mime-info \
    fonts-dejavu-core \
    libffi8 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-render.txt .

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements-render.txt

COPY . .

RUN SECRET_KEY=build-only-not-for-production DEBUG=True \
    python manage.py collectstatic --noinput

EXPOSE 3000

CMD ["sh", "-c", "set -e; echo MIGRATION_START; python manage.py migrate --noinput; echo MIGRATION_COMPLETE; if [ -n \"${BOOTSTRAP_ADMIN_PASSWORD:-}\" ] || [ -n \"${BOOTSTRAP_SUPERADMIN_PASSWORD:-}\" ]; then if [ -z \"${BOOTSTRAP_ADMIN_PASSWORD:-}\" ] || [ -z \"${BOOTSTRAP_SUPERADMIN_PASSWORD:-}\" ]; then echo BOOTSTRAP_ERROR_BOTH_PASSWORDS_REQUIRED; exit 1; fi; echo BOOTSTRAP_START; python manage.py bootstrap_deployment_users; echo BOOTSTRAP_COMPLETE; fi; echo GUNICORN_START; python -m gunicorn --version; echo GUNICORN_VERSION_CHECK_COMPLETE; exec python -m gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-3000} --worker-class gthread --workers 1 --threads 4 --timeout 120 --graceful-timeout 30 --keep-alive 5 --access-logfile - --error-logfile - --capture-output --log-level info"]
