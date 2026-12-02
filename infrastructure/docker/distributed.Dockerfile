FROM registry:3.0.0@sha256:6c5666b861f3505b116bb9aa9b25175e71210414bd010d92035ff64018f9457e AS distribution-upstream
FROM anchore/syft:v1.44.0@sha256:86fde6445b483d902fe011dd9f68c4987dd94e07da1e9edc004e3c2422650de6 AS syft-upstream
FROM nats:2.12-alpine@sha256:b270f5e2428354c0335612694d7dd2fb588148e567a5757fdff325ef9c9332e6 AS nats-upstream
FROM dxflrs/garage:v2.6.0@sha256:4b5a318fc9fe2fbec5d3af590eeafe05d83492e6411266fa0b9e215c20264013 AS garage-upstream

FROM python:3.11.18-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS base
ARG SOURCE_DATE_EPOCH=0
ENV PYTHONPATH=/app/src:/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

FROM base AS mesh-init
RUN install -d -m 0700 -o 999 -g 999 \
    /run/ump/admin /run/ump/artifact /run/ump/artifact-auth /run/ump/broker /run/ump/bus-admin /run/ump/client /run/ump/observer /run/ump/dispatcher /run/ump/runtime /run/ump/runtime-auth /run/ump/object /run/ump/extractor /run/ump/analyzer /run/ump/classifier /run/ump/aggregator /run/ump/echo \
    /run/ump/normalizer /run/ump/report-generator /run/ump/stats-v1 /run/ump/stats-v2 \
    /run/ump/factory /run/ump/builder /run/ump/validator /run/ump/policy /run/ump/controller /run/ump/operators /run/ump/approval \
    /run/ump/cognitive /run/ump/cognitive-test /run/ump/external /run/ump/cognitive-reporter \
    /run/ump/adaptive /run/ump/adaptive-validator /run/ump/adaptive-policy /run/ump/adaptive-test /run/ump/adaptive-analyzer /run/ump/experiment /run/ump/adaptive-evidence \
    /run/ump/studio /run/ump/studio-test \
    /run/ump/federation /run/ump/federation-admin /run/ump/federation-read \
    /run/ump/fed-proxy-classifier /run/ump/fed-proxy-analyzer /run/ump/fed-export-classifier /run/ump/fed-export-analyzer \
    && install -d -m 0755 -o 999 -g 999 /run/federation
COPY infrastructure/docker/phase2/init_mesh.py /app/
USER 999:999
CMD ["python", "init_mesh.py"]

FROM base AS broker
RUN install -d -m 0700 -o 999 -g 999 /data
COPY --from=nats-upstream /usr/local/bin/nats-server /nats-server
USER 999:999
CMD ["/nats-server", "-c", "/run/ump/broker/nats.conf"]

FROM base AS object-storage
RUN install -d -m 0700 -o 999 -g 999 /data
COPY --from=garage-upstream /garage /garage
COPY infrastructure/docker/phase2/garage.py /app/
USER 999:999
CMD ["python", "garage.py"]

FROM base AS app
COPY requirements-distributed.lock /app/
RUN python -m pip install --disable-pip-version-check --no-cache-dir --no-compile \
    --only-binary=:all: --require-hashes -r requirements-distributed.lock
COPY services/ /app/services/
COPY src/ /app/src/
COPY spec/schemas/ /app/spec/schemas/
COPY infrastructure/docker/phase2/ /app/phase2/
COPY infrastructure/docker/phase3/ /app/phase3/
COPY infrastructure/docker/phase4/ /app/phase4/
COPY infrastructure/docker/phase5/ /app/phase5/
COPY infrastructure/docker/phase6/ /app/phase6/
COPY infrastructure/docker/phase7/ /app/phase7/
COPY templates/factory/ /app/templates/factory/
USER 999:999

FROM app AS tools
ENV PYTHONPATH=/app/src:/app:/app/tests
COPY tests/ /app/tests/
COPY examples/ /app/examples/
CMD ["python", "-m", "unittest", "discover", "-s", "tests", "-v"]

FROM app AS factory-validator
COPY --from=syft-upstream /syft /syft

FROM base AS image-registry
RUN install -d -m 0700 -o 999 -g 999 /data
COPY --from=distribution-upstream /bin/registry /registry
COPY infrastructure/docker/phase3/registry.yaml /app/registry.yaml
USER 999:999
CMD ["/registry", "serve", "/app/registry.yaml"]
