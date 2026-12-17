# The tested gillbates-* wheels arrive as the named context `wheels` (ci.yml job `wheels`); this
# empty stage is only the default, so the file parses without it.
FROM scratch AS wheels

FROM python:3.14-slim AS base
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
# APP_HOME. The gillbates-* packages arrive as the stripped wheels CI tested, bind-mounted from the
# `wheels` context, so the image has neither git, the token nor their sources. pip is removed afterwards: its
# vendored copies are the only CVE source here and the daemon installs nothing at runtime.
COPY pyproject.toml README.md LICENSE ./
COPY app ./app
RUN --mount=type=bind,from=wheels,target=/tmp/libs-wheels \
    python -c 'import tomllib; print("\n".join(r for r in tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"] if not r.lower().startswith("gillbates-")))' \
       > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt /tmp/libs-wheels/gillbates_*.whl \
    && pip install --no-deps . \
    && pip check \
    && python -c 'import importlib, pathlib; [importlib.import_module(w.name.split("-")[0]) for w in pathlib.Path("/tmp/libs-wheels").glob("gillbates_*.whl")]' \
    && find /usr/local/lib -type d -name __pycache__ -path '*/gillbates_*' -prune -exec rm -rf {} + \
    && rm -f /tmp/requirements.txt \
    && python -m pip uninstall -y pip \
    && rm -rf ./app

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
