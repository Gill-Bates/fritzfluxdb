# Contributing

Developer notes for fritzFluxDB: local setup, tests, architecture, and the release process. User documentation is on the [documentation site](https://gill-bates.github.io/fritzfluxdb/).

## Local development

### Install dependencies

Use Python 3.14. The runtime dependencies are pinned in `pyproject.toml`.

```bash
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install '.[dev]'
```

The shared `gillbates-*` packages are installed from tags of the private `Gill-Bates/python-libraries`
repository, so the install needs git and read access to it. Only the job `wheels` in `ci.yml` uses the
repository secret `RELEASE_TOKEN` for that read access (as BuildKit secret `python_libraries_token`); it
builds the wheels once per run and architecture from the commits recorded in `uv.lock` (`tools/private_wheels.py`) and
exports them with the shared checker (pinned commit) and a `SHA256SUMS` list. The tests and the image verify the locked set and every hash, and install the public
dependencies from `uv.lock` with `--require-hashes --only-binary :all:`.
Pull requests from forks have no secret, so `wheels` and the jobs that need it are skipped. For local work on a package, install it
editable from a checkout (`pip install -e <checkout>/packages/<name>`) after the command above.

Direct starts do not load `.env` automatically. Export the variables in your shell (for example
`set -a; . ./.env; set +a` with a local `.env` holding your own values), or pass an INI file with
`--config`. Never put credentials into tracked files.

### Run the daemon

```bash
python -m app.main --help
python -m app.main --log-level DEBUG
python -m app.main --config /path/to/local.ini
```

The default config path is `app/fritzFlux.ini`; environment-based deployments commonly provide
the values directly instead. `-v` can increase verbosity, but verbose HTTP wire logging is
deliberately disabled to avoid exposing credentials.

### Run the documentation site

```bash
python tools/pyproject-deps.py docs > /tmp/requirements-docs.txt
python -m pip install -r /tmp/requirements-docs.txt
cp CHANGELOG.md docs/changelog.md && cp LICENSE docs/license.md   # Git-ignored build copies
zensical serve --config-file zensical.toml
```

Validate with `zensical build --config-file zensical.toml --strict --clean` and `python tools/docs_site_check.py`. The requirements file stays outside the
repository; `requirements*.txt` files must not be committed.

## Testing and releases

### Tests and lint

Install the runtime, test, and lint dependencies from `pyproject.toml`, then run the focused or
complete test suite from the repository root:

```bash
python -m pip install '.[dev]'
pytest -q -p no:xdist
ruff check .
```

The Docker shell entrypoint can be syntax-checked without starting a container:

```bash
bash -n docker/entrypoint.sh
```

Dashboard JSON should remain valid after edits:

```bash
find utils/grafana -name '*.json' -print0 | xargs -0 -n1 jq empty
```

### Documentation validation

```bash
zensical build --config-file zensical.toml --strict --clean
python tools/docs_site_check.py
```

Every page in the navigation must exist. Keep environment examples credential-free and update
configuration pages whenever the environment contract changes.

### Release metadata

The release version is stored in `pyproject.toml`; the application reads it from there. A source
checkout has no `BUILD_INFO` file, so it reports no commit and no build date.

| Item | Value |
| --- | --- |
| Build args | `APP_VERSION` (image label only), `VCS_REF` (commit), `BUILD_DATE` (UTC, ISO 8601) |
| `/app/BUILD_INFO` | Written by the Dockerfile with the keys `GIT_SHA` (value of `VCS_REF`) and `BUILD_DATE`; read at runtime for the banner. |
| OCI labels | `org.opencontainers.image.revision` is `VCS_REF`, `...created` is `BUILD_DATE`, `...version` is `APP_VERSION`. |
| Working-tree state | Not recorded: there is no dirty marker. |

Review `CHANGELOG.md` for user-visible changes before publishing a new image.
A version has the shape `MAJOR.MINOR.PATCH` with an optional pre-release suffix, for example
`2.0.0` or `1.7.0-rc1`. The job `manifest` in `ci.yml` enforces it.
`docs/changelog.md` and `docs/license.md` are copies that the docs build creates from `CHANGELOG.md`
and `LICENSE`; they are ignored by Git and must not be committed.

### Release flow
A release is built by `docker-build.yml` when a tag `vX.Y.Z` is pushed. The job `meta` checks these
conditions before anything is built:

- The tag version equals the `version` in `pyproject.toml`; `v2.0.0` requires `2.0.0`.
- The version has the shape described above.
- The tagged commit is contained in `main`. Every run that publishes is checked, also a manual one.
- A release runs from the tag `vX.Y.Z`; a manual run that releases must be dispatched on that tag.
- An existing tag `vX.Y.Z` points at the commit that is built.

| Job | What it does |
| --- | --- |
| `meta` | Resolves the platforms and the publish decision, then validates version, tag, and `main` ancestry. |
| `lint-test` | Calls `ci.yml`, the same gate as for pull requests. It also builds the `gillbates-*` wheels once per architecture. `build` starts only after it passed. |
| `registry-snapshot` | Records every digest the Docker Hub tags reach before anything is pushed. A failed snapshot only disables `prune-replaced`. |
| `build` | Builds the `amd64` and `arm64` images from the wheels `lint-test` built and tested in the same run (it never builds wheels itself), scans each with Trivy, declares and pushes the per-architecture tags `<version>-<arch>`. |
| `create-manifest` | Waits for `build` and `lint-test`, assembles the multi-arch index from the digests, writes it to the version tag, reads it back, and moves `latest` for the newest stable release. |
| `attest` | Attaches a build provenance attestation to the index digest. |
| `cleanup-arch-tags` | Always runs after a release attempt and deletes exactly the declared per-architecture tags. |
| `cleanup-dockerhub-tags` | Runs when `latest` moved: deletes older version tags, their architecture tags, and leftover `candidate-*` tags. |
| `create-release` | Deletes every GitHub Release of the tag, drafts a new one, attaches the Trivy reports, checks the asset list, and publishes it. |
| `prune-replaced` | Deletes the snapshot digests that no tag reaches any more, such as the image a rebuild replaced. |

The Trivy gate fails a publishing run on a HIGH or CRITICAL finding with an available fix that `.trivyignore` does not
exempt. A run with `push=false` enforces it only when `enforce_trivy_gate` is `true`. A report
without proof that the OS and Python packages were scanned counts as a scanner failure.

Docker Hub holds only the newest release. A rebuilt version replaces its version tag and, when it
is the newest stable release, `latest`; the replaced image is deleted afterwards. A re-run of an
older tag republishes its version tag but never moves `latest` backwards and deletes nothing. A
prerelease never moves `latest` and deletes no older release. Version tags are therefore not
immutable. `DOCKERHUB_TOKEN` needs the permissions Read, Write, and Delete.

Every job from `registry-snapshot` on that uses registry credentials or creates the release
references the GitHub environment `release`; so does `build`.

A failed job can be rerun from the Actions page for 30 days: the image digests and Trivy reports
that later jobs read are kept as artifacts for that time. After that window, start a new run for the
same tag with `workflow_dispatch`. A rerun of `create-release` replaces the GitHub Release again.

The inputs of a manual `workflow_dispatch` run are `push`, `platforms`, and `enforce_trivy_gate`.
Only a run with both platforms pushes images, writes version tags, and creates the GitHub Release;
a single-platform or `push=false` run builds and scans only.

### CI workflows and scripts
| Workflow | Trigger | Purpose |
| --- | --- | --- |
| `ci.yml` | Every branch push, pull requests to `main`, manual, and as release gate | Jobs `manifest`, `workflows` (actionlint, shellcheck), `zizmor`, `container` (Dockerfile and shell scripts), `wheels` (builds and checks the `gillbates-*` wheels once per architecture), `check (ruff)`, `check (pytest)`, and `source-scan` (Trivy secrets and misconfiguration). |
| `docker-build.yml` | Tag `v*`, manual | The release flow above. |
| `docs-build.yml` | Docs changes on `main` and in pull requests, manual, after a release, weekly | Jobs `build`, `security-scan` (Trivy over the frozen docs dependencies), `deploy` to GitHub Pages (from `main`, or from another branch through a manual run with the `deploy` input), and `report-failure` for the weekly run. |
| `security.yml` | Weekly, manual | Resolves the newest stable release on Docker Hub and rescans both platform digests with Trivy. |

`ruff` and `pytest` run as two parallel entries of the matrix job `check`. A failed weekly run
opens or updates one tracking issue instead of one issue per run. Every job starts with a checkout
and then `.github/scripts/ci_job_setup.py`, which prints the runner banner and points the temporary
directories at the job temp directory. The helper lives in the repository, so the checkout is the
only step that runs before the banner. The banner installs the latest `psutil`
wheel, deliberately unpinned, into the job temp directory to list the private addresses.

| Script | Used by | Purpose |
| --- | --- | --- |
| `.github/scripts/ci_job_setup.py` | All jobs | Runner banner and temporary directory setup. |
| `.github/scripts/create-release.js` | `create-release` | Replaces the GitHub Release and checks its assets. |
| `tools/release_meta.py` | `meta` | Build plan, version, tag, and `main` ancestry checks. |
| `tools/release_publish.py` | `build`, `create-manifest`, `security.yml` | Digest handling, index assembly, version tag and `latest` writes, and digest resolution. |
| `tools/release_newest.py` | `cleanup-arch-tags`, `cleanup-dockerhub-tags`, `security.yml` | Lists Docker Hub tags, finds the newest stable version, deletes declared architecture tags (`delete --intents-dir`), and older releases (`prune`). |
| `tools/prune_replaced.py` | `registry-snapshot`, `prune-replaced` | Records the digests the tags reach (`snapshot`) and deletes those no tag reaches any more (`prune`). |
| `tools/trivy_report.py` | `ci.yml`, `docker-build.yml`, `docs-build.yml`, `security.yml` | Evaluates a Trivy JSON report and proves the expected scan coverage. |
| `tools/failure_issue.py` | `security.yml`, `docs-build.yml` | Opens or updates the tracking issue of a failed run. |
| `tools/private_wheels.py` | `docker/Dockerfile.wheels`, `ci.yml`, `docker/Dockerfile`, `docker-build.yml` | Locked requirements of the `gillbates-*` packages, expected set for the shared checker, `SHA256SUMS` seal and verification of the artifact, import check of the image. |
| `tools/pyproject-deps.py` | `docs-build.yml` | Prints a dependency group of `pyproject.toml` as a requirements list. |

Every tool prints its usage with `--help`. Workflows are checked with actionlint and zizmor; the
exceptions of zizmor are listed with reasons in `.github/zizmor.yml`.

## Architecture

fritzFluxDB is a Python 3.14 asynchronous daemon. The container image installs the `app` package
with pip and starts it with `python -m app.main`.

```text
app/main.py
    ├── FritzBoxHandler          TR-064 service polling
    ├── FritzBoxLuaHandler       Lua polling on FRITZ!OS 7+
    ├── InfluxLogAndConfigWriter log and configuration measurements
    └── InfluxHandler            InfluxDB v1/v2 or QuestDB writer
```

### FRITZ!Box interfaces

The daemon talks to the FRITZ!Box over two separate interfaces. They differ in protocol, port,
login, and code path and are never mixed: a service definition belongs to exactly one of them.

```mermaid
flowchart LR
    subgraph D["fritzFluxDB daemon"]
        T["FritzBoxHandler<br/>gillbates-fritzbox-client"]
        L["FritzBoxLuaHandler"]
        WW["WAN watch<br/>(wan_watch_loop)"]
        Q["Measurement queue"]
        DB["Database writer"]
    end
    subgraph B["FRITZ!Box"]
        S["TR-064 SOAP service<br/>tr64desc.xml, igddesc.xml"]
        U["Web interface (Lua)<br/>login_sid.lua, data.lua,<br/>homeautoswitch.lua, foncalls_list.lua"]
    end
    T -->|"SOAP over HTTPS 49443, HTTP 49000<br/>HTTP Digest"| S
    WW -->|"SOAP, shared TR-064 session"| S
    L -->|"HTTPS 443 or HTTP 80<br/>session ID (SID)"| U
    T --> Q
    WW --> Q
    L --> Q
    Q --> DB
```

*Communication relationships inside the daemon and towards the FRITZ!Box. The table below lists the same two interfaces with their data.*

| Interface | Transport and port | Login | Data | Switch in the FRITZ!Box |
| --- | --- | --- | --- | --- |
| TR-064 (SOAP) | HTTPS `49443` or HTTP `49000`, detected automatically; `FRITZBOX_PORT` | HTTP Digest with the FRITZ!Box user | WAN and DSL status, device info, LAN and WLAN, remote access, MyFRITZ!, WAN interruption watch | **Allow access for applications**; if it is off, the daemon exits with `78` |
| Lua (web interface) | HTTPS `443` or HTTP `80` | Session ID from `login_sid.lua` | Smart home, call list, router log, VPN, network hosts, connection details, system and energy statistics | None; uses the normal web login |

TR-064 is the standard of the Broadband Forum (formerly DSL Forum) that AVM implements on the
FRITZ!Box. The daemon uses only TR-064, never TR-069 (CWMP): TR-069 is the protocol a provider uses
to manage the router remotely. The service definitions are in
`app/fritzbox/service_definitions/tr064.py` (TR-064) and in the other modules of that package
(Lua). Specification reference for the WAN PPP behavior:
[Polling and data model](https://gill-bates.github.io/fritzfluxdb/configuration/data-model/#wan-interruption-causes).

### Repository layout

| Path | Responsibility |
| --- | --- |
| `app/fritzbox/` | FRITZ!Box connections, parsing, and service definitions. |
| `app/influxdb/` | Backend configuration, HTTP writes, buffering, retry, and retention handling. |
| `app/utils/` | Part of the `app` package: command-line parsing (`cli_parser`), configuration loading (`configparser`), validated configuration models (`settings`, pydantic), logging (`log`), version and build metadata (`version`), shared helpers (`common`), measurement primitives (`measurement`), and the `fritzflux-cli` QuestDB admin tool (`questdb_admin`). |
| `docker/entrypoint.sh` | Watchdog, restart backoff, signal forwarding, and exit handling. |
| `utils/` (repository root) | Not importable code: backend-specific Grafana dashboard JSON files (`utils/grafana/`) and the QuestDB server configuration example (`utils/questdb/`). |
| `tools/` | Scripts that run in CI and during development, such as the release, Trivy report, and failure-issue tools. See [Contributing](#ci-workflows-and-scripts). |
| `.github/` | Workflows, the job setup helper, the release-notes script, and the zizmor configuration. |
| `tests/` | pytest suite for the `app` package (configuration, FRITZ!Box handlers, storage, shutdown, `fritzflux-cli`) and for the scripts in `tools/` and `.github/scripts/`. |

### Runtime flow

At startup the daemon reads environment variables, parses optional INI configuration, validates all handlers, and
connects to the FRITZ!Box. Producers put measurements into an asyncio queue. The database writer
consumes that queue, batches writes, and applies retry/backoff rules. Shutdown cancels producers,
drains the queue, then closes the writer and FRITZ!Box connections.

The `gillbates-fritzbox-client` package owns WAN interruption classification, tracking and
TR-064 polling. The handler runs the package watcher in its `wan_watch_loop` producer task.
It uses the shared FRITZ!Box session read-only,
takes it once per cycle, and never logs in, reconnects, or closes it. Producers are cancelled and
drained before the connection closes.

The package also provides the native TR-064 client using httpx2, HTTP Digest and bounded XML
parsing. It does not verify the FRITZ!Box certificate over HTTPS, because the box uses a
self-signed one; the `TR064_VERIFY_TLS` constant keeps that choice explicit in one place.
The serial number is used to derive the measurement/table name after the initial connection. This
is why dashboards must permit a configurable name.

`app/fritzbox/service_definitions/` defines poll intervals, metric names, types, tags and event
mapping for fritzFluxDB. It includes the Home Automation sample used by the application's test
mode. Those definitions depend on the measurement and dashboard contracts.

### Compatibility and safety decisions

| Area | Decision and reason |
| --- | --- |
| TR-064 trust (D1) | Preserve automatic HTTPS detection and unverified private box certificates. `FRITZBOX_CA_FILE` applies to Lua only; extending trust verification to TR-064 requires a separate configuration and security change. |
| XML parsing (D10) | Use `defusedxml` with bounded size, depth and element counts. Reject DTDs, entities and unsafe discovery URLs, including unsafe entries in the optional IGD description. |
| Forced disconnection (D11) | A newly reported forced-disconnect code supports `planned_disconnect / probable`, also without DSL or a sampled down state. It does not identify the initiator; router restart and observed sync loss take precedence. |
| HTTP 403 | Treat it as a transient action failure. A forbidden action alone cannot establish that credentials changed, so it does not trigger a login or exit 78. |
| QuestDB cleanup | `fritzflux-cli` deletes only metrics tables with matching persisted ownership IDs. Events tables and custom fallback names remain outside its deletion scope; suffix similarity is not proof of ownership. |
| WAN history | Interruption fields retain the raw table's history window. They are not rollup aggregates; adding them to a fixed view schema or moving them to events would require a separate data-model change. |
| Persisted identities | Keep existing metric names, call-list hashes and legacy display sentinels. Home-automation AINs are the stable `id`; missing host identifiers retain `unknown`. Heating codes 253/254 remain raw values. A display name is not a new identity. |
| Lua hardening | Lua responses reuse the bounded XML parser and protocol-error type. This is shared input hardening; it does not route Lua calls through SOAP. |
| Shutdown | Bound in-flight requests, queue draining and final flushing separately. The FRITZ!Box package supplies the request deadline of at most 10 s. The watchdog remains the hard process deadline. Lost buffered measurements are logged. |

Transport and parser similarities do not imply identical policies: SOAP and Lua have different
authentication and return contracts, table TTL helpers have different ownership rules, and firmware
definitions can evolve independently. Their safety and compatibility tests define those boundaries.
