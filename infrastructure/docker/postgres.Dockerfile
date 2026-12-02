FROM postgres:17.12-bookworm@sha256:1eff563f6c868b9b433566e9f3cf6e5c79fbd3b95bf70ec7277d376cdbfc50d7
ARG SOURCE_DATE_EPOCH=0
# UMP always starts PostgreSQL as UID 999. Drop the upstream root helper and
# the GnuPG runtime packages that bring an unused SQLite library into the image.
RUN rm /usr/local/bin/gosu \
    && apt-get purge -y --no-install-recommends gpg libsqlite3-0
COPY infrastructure/docker/ump.sql /docker-entrypoint-initdb.d/01-ump.sql
USER 999:999
