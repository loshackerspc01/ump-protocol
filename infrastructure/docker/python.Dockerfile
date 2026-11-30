FROM python:3.11.18-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS base
ARG SOURCE_DATE_EPOCH=0
ENV PYTHONPATH=/app/src:/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

FROM base AS secrets
RUN install -d -m 0700 -o 999 -g 999 /run/ump/admin /run/ump/registry /run/ump/runtime /run/ump/registration
COPY infrastructure/docker/init_secrets.py /app/
USER 999:999
CMD ["python", "init_secrets.py"]

FROM base AS app
COPY requirements.lock /app/
RUN python -m pip install --disable-pip-version-check --no-cache-dir --no-compile \
    --only-binary=:all: --require-hashes -r requirements.lock
COPY src/ /app/src/
COPY services/ /app/services/
COPY spec/schemas/ /app/spec/schemas/
USER 999:999

FROM app AS tools
ENV PYTHONPATH=/app/src:/app:/app/tests
COPY tests/ /app/tests/
COPY examples/ /app/examples/
CMD ["python", "-m", "unittest", "discover", "-s", "tests", "-v"]
