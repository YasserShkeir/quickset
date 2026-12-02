# The image of the example: quickset from this checkout, django-bolt from PyPI.
# Build it from the root of the repository (compose.yaml does).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install . "psycopg[binary]>=3.3"

WORKDIR /app
COPY examples/blog ./

CMD ["sh", "-c", "python manage.py migrate --no-input && python manage.py seed && python manage.py runbolt --host 0.0.0.0 --port 8000 --no-admin"]
