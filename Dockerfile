# Python 3.11 slim image with the Civix AI platform.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System dependencies required to build psycopg/asyncpg and geo libs if needed.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential gcc \
    && rm -rf /var/lib/apt/lists/*

# Install the package. Source is required by setuptools package discovery;
# keeping this explicit also prevents the historical empty-wheel build.
COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install --upgrade pip \
    && pip install ".[photo-ai]"

COPY alembic ./alembic
COPY alembic.ini ./alembic.ini

RUN useradd --create-home --uid 10001 civix \
    && chown -R civix:civix /app
USER civix

EXPOSE 8000

# Run migrations then start the API server.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.api.main:app --host 0.0.0.0 --port 8000"]
