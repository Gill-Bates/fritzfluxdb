# syntax=docker/dockerfile:1
# Builder and runtime share one Python base digest (docker/Dockerfile.wheels; tests/test_private_wheels.py).
ARG PYTHON_IMAGE=python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f

# The tested gillbates-* wheels arrive as the named context `wheels` (ci.yml job `wheels`); this
# empty stage is only the default, so the file parses without it.
FROM scratch AS wheels

# uv only exports the locked public requirements here; it never reaches the runtime stage.
FROM ${UV_IMAGE} AS uv
FROM ${PYTHON_IMAGE} AS requirements
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY --from=uv /uv /usr/local/bin/uv
RUN --mount=type=bind,source=pyproject.toml,target=/src/pyproject.toml \
    --mount=type=bind,source=uv.lock,target=/src/uv.lock \
    cd /src \
    && uv export --frozen --no-dev --no-emit-project --no-annotate --no-header | { grep -v '^gillbates-' || true; } > /requirements.txt \
    && test -s /requirements.txt

# Upstream librespeed-cli (LGPL-3.0, licence shipped beside it); the Debian package predates --json-stream.
FROM ${PYTHON_IMAGE} AS librespeed
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG LIBRESPEED_CLI_VERSION=1.0.15
ARG LIBRESPEED_CLI_SHA256_AMD64=78c94e6e9cdd69bc4c3fb393ef12a132363a0e9b3f725c5cfd193de5b66e11de
ARG LIBRESPEED_CLI_SHA256_ARM64=ebba182d9bc9cda28f2e1c3be829d71acd2440d4794b7aa7998ce4e40e8a2f0f
ARG TARGETARCH
RUN case "$TARGETARCH" in \
        amd64) sha256="$LIBRESPEED_CLI_SHA256_AMD64" ;; \
        arm64) sha256="$LIBRESPEED_CLI_SHA256_ARM64" ;; \
        *) echo "unsupported TARGETARCH: $TARGETARCH" >&2; exit 1 ;; \
    esac; \
    url="https://github.com/librespeed/speedtest-cli/releases/download/v${LIBRESPEED_CLI_VERSION}/librespeed-cli_${LIBRESPEED_CLI_VERSION}_linux_${TARGETARCH}.tar.gz"; \
    python -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], "/tmp/cli.tar.gz")' "$url"; \
    echo "$sha256  /tmp/cli.tar.gz" | sha256sum -c -; \
    mkdir -p /out; \
    tar -xzf /tmp/cli.tar.gz -C /out librespeed-cli LICENSE

FROM ${PYTHON_IMAGE} AS base
SHELL ["/bin/sh", "-eu", "-c"]

# --- Runtime environment ---------------------------------------------------
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Berlin \
    APP_HOME=/app

WORKDIR ${APP_HOME}

# upgrade first: picks up Debian security fixes already published for the
# base image's packages (e.g. perl-base, libsqlite3, gzip, libpcre2) that
# python:3.14-slim-trixie has not yet rebuilt with, so the Trivy release gate
# does not fail on CVEs Debian already fixed upstream.
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends tini tzdata \
    && rm -rf /var/lib/apt/lists/*

# --- Python package (cached layer) ------------------------------------------
# The app is installed as the "fritzfluxdb" distribution into site-packages (not also
# copied to /app/app); app/utils/version.py reads the version from the pyproject.toml in
# APP_HOME. The public dependencies install from the hashed export of uv.lock; the gillbates-* packages arrive as the stripped
# wheels CI tested, checked against uv.lock from the `wheels` context (the job verified SHA256SUMS before passing it), so the image has neither git, the token nor their sources. pip is removed afterwards: its
# vendored copies are the only CVE source here and the daemon installs nothing at runtime.
COPY pyproject.toml README.md LICENSE ./
COPY app ./app
RUN --mount=type=bind,from=wheels,target=/tmp/libs-wheels \
    --mount=type=bind,from=requirements,source=/requirements.txt,target=/tmp/requirements.txt \
    --mount=type=bind,source=tools/private_wheels.py,target=/tmp/private_wheels.py \
    --mount=type=bind,source=uv.lock,target=/tmp/uv.lock \
    pip install --require-hashes --only-binary :all: --no-deps -r /tmp/requirements.txt \
    && python /tmp/private_wheels.py --lock /tmp/uv.lock wheels /tmp/libs-wheels > /tmp/wheel-paths \
    && pip install --no-deps $(cat /tmp/wheel-paths) \
    && rm -f /tmp/wheel-paths \
    && pip install --no-deps . \
    && pip check \
    && python -c 'import importlib, pathlib; [importlib.import_module(w.name.split("-")[0]) for w in pathlib.Path("/tmp/libs-wheels").glob("gillbates_*.whl")]' \
    && find /usr/local/lib -type d -name __pycache__ -path '*/gillbates_*' -prune -exec rm -rf {} + \
    && python -m pip uninstall -y pip \
    && rm -rf ./app

# gillbates-speedtest only runs the binary from this trusted location.
COPY --from=librespeed --chmod=0755 /out/librespeed-cli /usr/local/bin/librespeed-cli
COPY --from=librespeed --chmod=0444 /out/LICENSE /usr/share/doc/librespeed-cli/LICENSE
RUN librespeed-cli --version

# --- Entrypoint watchdog ----------------------------------------------------
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh

# --- Build-time sanity check + privilege drop (single layer) ---------------
# app/ now lives in site-packages (installed above), not under /app, so its
# path is resolved via the import system rather than assumed as /app/app.
RUN chmod 0555 /usr/local/bin/entrypoint.sh \
    && python -c "import app.main" \
    && python -m compileall -q "$(python -c 'import app, os; print(os.path.dirname(app.__file__))')" \
    && groupadd --gid 10001 fritzfluxdb \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin fritzfluxdb \
    && chmod -R a-w /app

# --- Greeting for interactive shells (docker exec -it ... bash|sh) ---------
# bash reads /etc/bash.bashrc, sh reads the file named by ENV; the daemon is
# unaffected because both only apply to interactive shells.
RUN printf '%s\n' 'case $- in *i*) printf "\nWelcome to FritzFluxDB - run fritzflux-cli --help for details.\n\n" ;; esac' \
      > /etc/fritzfluxdb-welcome.sh \
    && printf '%s\n' '. /etc/fritzfluxdb-welcome.sh' >> /etc/bash.bashrc
ENV ENV=/etc/fritzfluxdb-welcome.sh

# --- Watchdog tuning (overridable at runtime) ------------------------------
ENV WATCHDOG_RESTART_DELAY=10 \
    WATCHDOG_MAX_RESTART_DELAY=300 \
    WATCHDOG_MAX_RESTARTS=10 \
    WATCHDOG_BACKOFF_RESET_AFTER=3600 \
    WATCHDOG_SHUTDOWN_TIMEOUT=35

# --- Build-time metadata (populated from the CI build args) -----------------
# Declared last on purpose: every RUN after an ARG sees it as an environment
# variable, so a per-build value (VCS_REF, BUILD_DATE) declared earlier would
# invalidate the apt and pip layers on every build. BUILD_INFO is written here,
# inside the image, so no host file has to be generated and cleaned up; the
# banner reads it via app/utils/version.py.
ARG APP_VERSION="dev"
ARG VCS_REF="dev"
ARG BUILD_DATE=""
LABEL org.opencontainers.image.title="fritzFluxDB" \
      org.opencontainers.image.description="Tiny daemon fetching FritzBox data into InfluxDB or QuestDB" \
      org.opencontainers.image.source="https://github.com/Gill-Bates/fritzfluxdb" \
      org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.licenses="MPL-2.0"
RUN printf 'GIT_SHA=%s\nBUILD_DATE=%s\n' "${VCS_REF}" "${BUILD_DATE}" > /app/BUILD_INFO \
    && chmod 0444 /app/BUILD_INFO
USER 10001:10001
# tini as PID 1 -> entrypoint watchdog -> CMD.
# CMD is the default command the watchdog supervises; override it (e.g.
# `docker run <image> python -m app.main --help`) to run one-off commands.
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/entrypoint.sh"]
CMD ["python", "-m", "app.main"]
