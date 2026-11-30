FROM postgres:17.12-bookworm@sha256:1eff563f6c868b9b433566e9f3cf6e5c79fbd3b95bf70ec7277d376cdbfc50d7
ARG SOURCE_DATE_EPOCH=0
COPY infrastructure/docker/ump.sql /docker-entrypoint-initdb.d/01-ump.sql
USER 999:999
