# AGENTS.md

**License:** fritzfluxdb is MPL-2.0 (`LICENSE`); the private `gillbates-*` packages are proprietary and ship only compiled.

House rules for anyone, human or agent, who changes this repository. This is the root-level contract for the application. Keep statements aligned with the actual code and workflows; update this file in the same commit whenever a stated contract changes.

## Repository contract

- **Single manifest:** `pyproject.toml` declares the application version and runtime/development dependencies. Direct public dependencies use `==`. Private `gillbates-*` dependencies use the release-tag syntax validated by `tools/check_manifest.py`, and `uv.lock` records the resolved versions and commits. The wheel builder builds the locked commits (`tools/private_wheels.py requirements`) and fails when a manifest tag and the lock disagree; Git access is limited to the `wheels` job (`RELEASE_TOKEN` via BuildKit secret `python_libraries_token`). `requirements*.txt`, `VERSION`, and `ruff.toml` must not return (the CI `manifest` job rejects them).
- **Private packages ship compiled only and are built once:** the `ci.yml` job `wheels` builds the `gillbates-*` wheels once per run and architecture with `docker/Dockerfile.wheels` (native runner, BuildKit secret, the Python base digest of `docker/Dockerfile`) and fetches the shared checker (`check_private_packages.py`, `cython_packages.py` from `.github/scripts` of `python-libraries`) at the full commit `ARG SHARED_CHECKER_COMMIT` of that Dockerfile, the only pin. It runs the checker's `wheels` check against the expected set generated from `uv.lock` (`private_wheels.py expected`), then seals the artifact: `wheels/*.whl`, `checker/` with both checker files and `SHA256SUMS` beside them, covering every file but itself, and runs `tools/private_wheels.py verify` there. Consumers verify the list on the runner (it also requires both checker files) and pass only `wheels/` as the build context. The artifact name carries the architecture only, because the ABI is fixed (`wheels-amd64`, `wheels-arm64`). The `check` legs verify and install `wheels-amd64`. `docker-build.yml` passes `wheels-<arch>` from the same run to `docker/Dockerfile` as the named build context `wheels`. The image build verifies the locked set (the runner has already verified the hashes), and `docker-build.yml` checks the recorded image ID per architecture with the artifact's checker (`tree`, expected set from the checked-out `uv.lock`, read-only mounts, no network, the image's Python) and `private_wheels.py imports` (every compiled module loads). This reuses the amd64 wheels tested by pytest and the arm64 wheels checked by the wheel gate. The runtime stage has no git, compiler or token. Local builds produce `./wheel-artifact` first (`setup.conf`). Pinned releases must therefore be Cython-compiled and stripped; the application code itself ships as source, as in fetchly.
- **Mandatory stack and checks:** **Ruff, pytest, and Pydantic are required.** Ruff checks the Python code, pytest runs the test suite, and Pydantic is the required validation/modeling dependency. Declare and pin the relevant dependencies exclusively in `pyproject.toml` (Ruff and pytest as development dependencies; Pydantic as a runtime dependency). Do not remove or bypass these requirements.
- **Python:** The application and its pinned `gillbates-*` packages require `>=3.14,<3.15`. CI and the Dockerfile use Python 3.14.
- **Version shape:** `X.Y.Z` with an optional prerelease suffix matching `^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$`. This contract is checked by the `manifest` job in `.github/workflows/ci.yml`. The release tag is `v` followed by the `pyproject.toml` version.
- **Layout:** `app/fritzbox/` (FRITZ!Box access), `app/influxdb/` (InfluxDB and QuestDB writing), `app/monitoring/` (public address and speedtest monitoring), `app/utils/` (CLI, configuration, logging, version, measurement model, worker supervision in `supervision.py`, `fritzflux-cli`), `app/main.py`. The repository-root `utils/` holds Grafana dashboards and a QuestDB server configuration example. Use absolute imports (`app.…`). The dashboards in `utils/grafana/questdb_dashboards/` are generated from `influx2_dashboards/` by `tools/build_questdb_dashboards.py`; change the source or the generator and regenerate, never edit them by hand.
- **QuestDB rollup release:** a QuestDB client upgrade that changes rollup definitions uses new view names and never adopts existing views or migrates their history. Preserve the prior views and use a new schema suffix; operators may remove the superseded views after they no longer need their data.
- **Build metadata:** The Dockerfile writes `/app/BUILD_INFO` (keys `GIT_SHA` and `BUILD_DATE`) from build arguments `VCS_REF` and `BUILD_DATE`; the version comes from `pyproject.toml`. No host-side `BUILD_INFO` is generated, and `.dockerignore` excludes a stray copy.
- **Exit codes:** `78` is a permanent configuration error, including a missing or invalid configuration file, an invalid log level, rejected FRITZ!Box credentials, TR-064 access switched off in the FRITZ!Box, credentials or permissions rejected by InfluxDB or QuestDB (HTTP 401/403, also while running), a missing InfluxDB database, organization or bucket (HTTP 404), and a QuestDB older than version 10 or with an unreadable version (the watchdog in `docker/entrypoint.sh` parks instead of restarting the daemon and exiting, so the restart policy does not loop; the healthcheck reports unhealthy); `1` is any other failure; an unreachable FRITZ!Box or database is never `78`. A crashed or hung producer, WAN-watch, public-IP or speedtest task is restarted in-process; a degraded one leaves the exit code alone and makes the healthcheck fail through `/tmp/fritzfluxdb.degraded`, while a `PermanentConfigError` in any task is never retried and still ends the process with `78`. An external container restart policy may restart the container independently of the watchdog.

## Language

- Code comments, log messages, and console output: English; comments are at most two lines and explain why rather than what.
- Documentation (`README.md`, `docs/`, `CHANGELOG.md`): English.
- Communication with the maintainer in the IDE: German is fine.

## Dependencies and tooling

- **Dependencies:** Maintain runtime and development dependency pins in `pyproject.toml` and regenerate the tracked `uv.lock` with uv when dependency resolution changes. Use the latest available stable version of external CI helpers. CI-only helper packages such as `psutil` in `.github/scripts/ci_job_setup.py` are installed unpinned.
- **Supply-chain integrity controls:** Third-party GitHub Actions reference a reviewed full commit SHA with a human-readable version comment. `actionlint` comes from a checksum-verified release, and `zizmor` uses the exact workflow version. Follow the build and release artifact contract below for Trivy versioning.
- Never invent an action SHA or a release checksum. Verify it against the publisher's authoritative release information before proposing a change.
- **Trivy scanning is mandatory.** CI must run source secret and configuration scans; image builds/releases must run the container vulnerability scan. Scans run on push, pull request and release; there is no scheduled scan. A missing, failed, disabled, or unverifiable scan must never be counted as a passing security gate. Apply the finding policy configured in CI; do not silently skip or weaken it.

## Checks before handing over

Run checks relevant to the change. Run the local checks below where the tools and inputs are available, together with manifest validation and the applicable mandatory Trivy scans from `ci.yml`:

```bash
python tools/pyproject-deps.py dev > /tmp/req-dev.txt && python tools/pyproject-deps.py > /tmp/req.txt
ruff check .          # Repo configuration and Ruff pin live in pyproject.toml
pytest -q -p no:xdist   # As in CI: one process, random order (pytest-randomly); an empty suite fails
bash -n docker/entrypoint.sh && shellcheck docker/entrypoint.sh
docker build --check -f docker/Dockerfile .
docker build --check -f docker/Dockerfile.wheels .
actionlint             # Reads .github/actionlint.yaml
zizmor --no-progress --format=github .github/workflows
```

- **Ruff and pytest are mandatory gates**, not optional advice. Only `ruff check .` is enforced; `ruff format` is not a gate. Add or update tests for behavior changes.
- **Trivy is also mandatory:** run the source and/or image scans applicable to the change using the commands configured in CI. A scan that cannot be performed must be reported as unverified, never marked successful. Do not substitute a made-up local command for the workflow's actual invocation.
- Create virtual environments and temporary files outside the repository; remove them afterwards.

## Pipeline

| Workflow | Role |
| --- | --- |
| `ci.yml` | Gate on branch pushes and PRs to `main`, also called by the release: `manifest`, `workflows` (actionlint), `zizmor`, `container`, `wheels` (once per architecture), `check` (matrix: `ruff` and `pytest` in parallel, installing those wheels), `source-scan` (mandatory Trivy secret and misconfiguration scanning). |
| `docker-build.yml` | Tag `v*` or manual dispatch. `meta` → `lint-test` (calls `ci.yml`) and `registry-snapshot` → `build` (starts only after `lint-test` passed) (per architecture: downloads the wheels of that run, smoke test, mandatory Trivy scan of the recorded image ID, fragment push after an ID check) → `create-manifest` (waits for `build` and `lint-test`; version tag, replaced on rebuild; `latest` only for the newest stable) → `attest` → `cleanup-arch-tags` (always) → `cleanup-dockerhub-tags` (deletes older releases) → `create-release` (replaces the release) → `prune-replaced` (deletes replaced untagged objects). Docker Hub keeps only the newest release; `DOCKERHUB_TOKEN` needs Read, Write and Delete. |
| `docs-build.yml` | Zensical build (`zensical.toml` at the repository root), link check, dependency scan (Trivy), deploy to GitHub Pages from `main` (another branch only by manual dispatch with `deploy`); PRs never deploy. Also runs after a successful `v*` tag run of `docker-build.yml`. |
| `security.yml` | Manual Trivy rescan of the newest stable published release per platform digest; the verdict derives from the complete report, and a failed run opens or updates a tracking issue. |

- Every job with `steps:` starts with checkout and then `python3 .github/scripts/ci_job_setup.py` (runner banner, temporary directories on `RUNNER_TEMP`). Jobs that call a reusable workflow use the called workflow's setup steps.
- No `${{ }}` expressions inside a `run:` or `script:` body: pass values through `env:`.
- Calling scripts live in `.github/scripts/` and `tools/` (`release_*.py`, `prune_replaced.py`, `trivy_report.py`, `install_trivy.py`, `failure_issue.py`, `ci_output.py`). Logic involving branches or parsing belongs there, with tests, not inline in workflows.
- Never start a release from an agent: no tag pushes, manual `docker-build.yml` dispatch, or changes to repository secrets or environment settings without explicit maintainer authorization.

## Build and release artifacts

Use the `ci-pipelines` release and Trivy gate rules for pipeline changes. Build each release
image once per target platform. Smoke-test and scan that image in the local Docker store, verify
its image ID before pushing, and build the multi-arch index from the platform digests returned by
the pushes. Attach attestations to the published digest. Use the scanner supplied by a reviewed,
SHA-pinned Trivy action, or a release CLI verified by checksum or signature. Retain the full
vulnerability report before filtering the blocking verdict. There is no scheduled scan;
a manual rescan scans the published platform digests.

Use the `python` compiled-distributions, `docker`, and `ci-pipelines` rules for `gillbates-*`.
Build the stripped Cython wheels once per run, source revision, target platform and Python ABI.
Use the locked source commit or an explicitly pinned commit for the build. Release tags name the
versions. Before export, check the expected names and versions, the wheel content allowlist,
and native ELF modules without `.symtab`, `.debug_*` or `.zdebug_*` sections. Use the producer
repository's versioned wheel and installed-tree checker. Where a local copy is still needed,
generate it from the shared source and check it for drift. Tests and the image build reuse the
same artifact for their variant and verify the exact file set and SHA-256 hashes.
Pass wheels as a named build context and scope Git credentials to the wheel builder as a BuildKit
secret. Keep private implementation sources out of all shipped layers. Check the installed
packages and native imports in the finished image on each shipped platform. Align the builder
and runtime base by digest. Use the same locked public runtime dependencies and install them
from hash-checked wheels in tests and the image.

- **Runner labels:** `runs-on` and matrix runners use concrete OS-version labels, never `-latest`.
  x64 and arm64 run on the same Ubuntu version (currently `ubuntu-26.04` and `ubuntu-26.04-arm`).
  Take the newest stable label from the GitHub runner table and re-check it with each pipeline
  change. Both labels are registered in `.github/actionlint.yaml` (maintainer-approved exception,
  because the pinned actionlint predates them); remove the entries once it knows them. Changing the
  version means changing the workflows, the places that mirror the label (the matrix of `ci.yml` and the `ALL_PLATFORMS` literal of `tools/release_meta.py`, which the release matrix reads), the actionlint
  entries and this bullet together.

**Current implementation**

`ci.yml` builds the private wheels and `docker-build.yml` checks the installed tree, scans the
loaded image and pushes it. Builder and runtime image share one Python base, pinned by index digest (`ARG PYTHON_IMAGE`, kept equal by `tests/test_private_wheels.py`). Tests and the image install the public dependencies from `uv export` of `uv.lock` with `--require-hashes --only-binary :all:`; the private wheels follow as file paths in a separate `--no-deps` step and `pip check`. uv is pinned (`0.14.0`): `astral-sh/setup-uv` in CI, and a digest-pinned `ghcr.io/astral-sh/uv` stage in `docker/Dockerfile` that never reaches the runtime stage. The image also ships the upstream `librespeed-cli`, which `gillbates-speedtest` runs from `/usr/local/bin`; `docker/Dockerfile` pins its version and per-architecture SHA-256. `ci.yml` runs `uv lock --check`, which needs no token while the lock matches `pyproject.toml`. `setuptools` for `pip install --no-deps .` is still fetched unhashed as a build requirement. The build job records the local image ID (config digest with the classic image store, manifest digest with the containerd store) right after the build; smoke test, installed-tree checks and Trivy refer to it, and `release_publish.py push` fails before the push when the tag no longer names that ID. The platform digest is the single `digest:` line of the push output, so the ID and the digest are not compared by value: the proof is that the pushed tag named the scanned ID and the registry reported the digest of that push. Trivy is the default of the SHA-pinned action (v0.70.0); the `ci.yml` source scan installs v0.70.0 from a SHA-256-verified archive (`tools/install_trivy.py`). Each vulnerability scan writes the complete JSON report; `tools/trivy_report.py` derives the verdict from it (fixable CRITICAL/HIGH block, unexpired `.trivyignore` entries apply, unfixed ones are counted). Open gap: the `setuptools` build requirement above is the only one known.

## Changelog

`CHANGELOG.md` lists user-visible changes per release, newest first, with short bullets that start with a group marker (New, Changed, Fix, or Security, in that order) and run one or two sentences from the end user's point of view. Refactoring, tests, and other internal changes are excluded.

## Git

- Work on the checked-out branch. Do not create a branch, worktree, or merge request unless the maintainer asks.
- Commit only when asked, with an English commit message based on the diff; never push unless asked.
- Do not add `Co-authored-by` trailers.
