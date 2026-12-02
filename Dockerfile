# OrbitCu runtime image: the `orbitcu` CLI, no data, no secrets.
#
#   docker build -t orbitcu:dev .
#   docker run --rm orbitcu:dev --help
#   docker run --rm --env-file .env -v "$PWD/work:/work" orbitcu:dev statusmap --months 3
#
# Details: the report, section Deployment

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE}

# docker/requirements.lock = pinned versions (reproducible build).
# --build-arg LOCK=none resolves fresh versions from pyproject.toml instead.
ARG LOCK=docker/requirements.lock

LABEL org.opencontainers.image.title="orbitcu" \
      org.opencontainers.image.description="OrbitCu satellite monitoring of copper smelters (CLI)" \
      org.opencontainers.image.source="https://github.com/RobinDemClu/OrbitCu---SWE"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# libexpat1: required by the rasterio wheel (absent from the slim image).
# tini: PID 1 that forwards SIGTERM, so `docker stop` / pod deletion stops the CLI cleanly.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libexpat1 tini \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 10001 orbitcu \
 && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin orbitcu

WORKDIR /app

# 1) Third-party dependencies (cached layer, changes only with the lock file)
COPY docker/requirements.lock docker/requirements.lock
RUN if [ "$LOCK" != "none" ]; then pip install -r "$LOCK"; fi

# 2) OrbitCu itself. Editable install on purpose: sites.REPO_ROOT is
#    Path(__file__).parents[2], so the package must stay next to data/registry
#    and data/reference (a plain `pip install .` cannot find the registry).
COPY pyproject.toml README.md ./
COPY src/ src/
COPY data/registry/ data/registry/
COPY data/reference/ data/reference/
RUN pip install -e ".[era5,s5p,emissions]" \
 && pip check

# Storage tools (the report, section Deployment): pre-upload check and inventory of /work
COPY infra/storage/ infra/storage/
# Daily pipeline run by the CronJob orbitcu-daily (the report, section Deployment)
COPY infra/scripts/ infra/scripts/

# Working directory for output/ and cache/ (mount a volume here)
RUN mkdir -p /work && chown orbitcu:orbitcu /work
USER 10001:10001
ENV HOME=/home/orbitcu
WORKDIR /work

ENTRYPOINT ["/usr/bin/tini", "--", "orbitcu"]
CMD ["--help"]
