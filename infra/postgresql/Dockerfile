# PostgreSQL 17.12 - Aurora local development image.
# Pinned upstream multi-architecture image.
ARG BASE_IMAGE=postgres:17-alpine@sha256:af0fdbc877fc571fd90e131fc083cd84b6ab35e2123a34192592c016cffb8428

FROM ${BASE_IMAGE} AS sanitized

USER 0:0

# Root-to-postgres privilege switching is not required.
# Aurora runs PostgreSQL directly as UID/GID 70.
RUN rm /usr/local/bin/gosu \
    && test ! -e /usr/local/bin/gosu

# Reconstruct the filesystem without retaining the
# vulnerable executable in historical image layers.
FROM scratch

COPY --from=sanitized / /

ENV PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    LANG="en_US.utf8" \
    PG_MAJOR="17" \
    PG_VERSION="17.12" \
    PG_SHA256="9cf136a703d8ee2f83465c43be4e9e8e7930c82b0bfba13be7e2537be769ac55" \
    DOCKER_PG_LLVM_DEPS="llvm22-dev clang22" \
    PGDATA="/var/lib/postgresql/data"

WORKDIR /

USER 70:70

VOLUME ["/var/lib/postgresql/data"]

EXPOSE 5432

STOPSIGNAL SIGINT

ENTRYPOINT ["docker-entrypoint.sh"]

CMD ["postgres"]
