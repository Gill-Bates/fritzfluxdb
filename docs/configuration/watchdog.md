# Docker watchdog

A watchdog in the container image supervises the daemon. Its reaction depends on the
daemon's exit status:

| Daemon exit status | Watchdog reaction |
| --- | --- |
| `0`, `129`, `130`, `143` | Clean exit or signal termination: the watchdog stops with status `0`. |
| `78` | Permanent configuration error: the watchdog [parks](#parked-state-after-a-configuration-error). |
| Any other non-zero | Restart with exponential backoff until `WATCHDOG_MAX_RESTARTS` consecutive failures; then the watchdog exits with the last status so Compose or another orchestrator applies its restart policy. |

## Settings

| Variable | Default | Valid range / meaning |
| --- | --- | --- |
| `WATCHDOG_RESTART_DELAY` | `10` | Initial delay in seconds; max `3600`. |
| `WATCHDOG_MAX_RESTART_DELAY` | `300` | Backoff cap in seconds; max `86400`. |
| `WATCHDOG_MAX_RESTARTS` | `10` | Consecutive failures before giving up; max `1000`. |
| `WATCHDOG_BACKOFF_RESET_AFTER` | `3600` | Stable runtime in seconds before counters reset; max `604800`. |
| `WATCHDOG_SHUTDOWN_TIMEOUT` | `35` | Grace period before SIGKILL; max `300`. |

All values must be positive integers up to the maximum (`0`, `00`, ... are rejected; leading zeros are read as
decimal). An invalid value stops the container with exit status `2`. The daemon needs up to 25 seconds to shut down (5 s for in-flight FRITZ!Box requests, 10 s to
drain the queue, 10 s for the final database flush) plus a 5 second reserve, so keep the shutdown
timeout above 30 and the Compose `stop_grace_period` (40 s) above the shutdown timeout. If the initial delay
exceeds the cap, the cap is used.

The `fritzflux-cli` commands `drop-all` and `drop-box` also park the watchdog, so the dropped tables are not
re-created (see [Admin CLI](../storage/questdb.md#admin-cli)).

## Parked state after a configuration error

Exit status `78` means the configuration is invalid, so a restart cannot help. This includes
credentials or permissions rejected by the FRITZ!Box or the database, a missing InfluxDB database,
organization or bucket, and TR-064 access switched off in the FRITZ!Box (see
[Startup preflight](../configuration/data-model.md#startup-preflight)). The watchdog logs
the error once, removes the daemon PID file and idles without using CPU. The retry counter and
backoff do not apply. The watchdog stays alive on purpose: if it exited, `restart: unless-stopped`
would restart the container in a loop.

| Aspect | Behaviour |
| --- | --- |
| Container state | Running; the Compose healthcheck probes the PID file, so it reports `unhealthy`. |
| `docker stop`, `SIGTERM`, `SIGINT` | End the parked watchdog immediately with status `0`. |
| Corrected `.env` | Not applied automatically. Restart explicitly, for example `docker compose restart fritzfluxdb`. |

## In-process supervision

Inside the daemon, the FRITZ!Box pollers, the log forwarder, the WAN watch, the public IP monitor and the speedtest
scheduler run under a supervisor. A task that
crashes or stops responding is restarted with a growing delay (1 s up to 60 s) instead of ending the container.
The measurement writer is not restarted this way; if it ends, the daemon exits as before.

| Situation | Behaviour |
| --- | --- |
| A task crashes once or twice | The traceback is logged, the task restarts after the delay; the daemon keeps running. |
| 5 crashes within 5 minutes, or 3 hangs within 24 hours | The task is `degraded`: one `ERROR` line says `is degraded`, and it is retried every 5 minutes. The daemon exit status does not change. |
| A hung task cannot be cancelled | The task is `degraded`, but its restart is held until the stuck task ends; a second worker is not started alongside it. |
| A degraded task runs stably again | One `INFO` line says `recovered`. |
| A permanent configuration error in a task | Never retried; the daemon shuts down in order and exits with status `78`. |

While a task is degraded, the daemon writes `/tmp/fritzfluxdb.degraded` and the Compose healthcheck reports
`unhealthy`. The file is removed after recovery and on shutdown. An outage of the FRITZ!Box or the database is not
a crash and does not mark a task degraded.
