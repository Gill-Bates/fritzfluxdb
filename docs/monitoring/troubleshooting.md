# Troubleshooting

## Container is unhealthy or stops

Inspect the logs first (use the Compose file of your backend):

```bash
docker compose -f docker/docker-compose.questdb.yml logs --tail=200 fritzfluxdb
```

| Symptom | Cause | Action |
| --- | --- | --- |
| Running, `unhealthy`, log says `permanent configuration error` | The daemon exited with status `78`; the watchdog is [parked](../configuration/watchdog.md#parked-state-after-a-configuration-error). The log line above names the offending option, or a configuration file that cannot be read; see [Validation](../configuration/environment.md#validation). | Fix `.env`, then `docker compose restart fritzfluxdb`. |
| Log says `rejected the configured credentials`, `not found`, or `TR-064 access is disabled` | Startup preflight: the FRITZ!Box or database rejected the credentials, the InfluxDB database, organization or bucket is missing, or TR-064 is switched off. See [Startup preflight](../configuration/data-model.md#startup-preflight). | Correct the setting (during operation, the FRITZ!Box rejections apply after 3 consecutive rejected login attempts, also when the password was changed and every TR-064 action answers `401`; a `401` on only some actions, or on all of them while the login is accepted, means the user lacks the right for them and never stops the daemon), or enable **Home Network > Network > Network Settings > Allow access for applications** in the FRITZ!Box, then restart the container. |
| Running, `unhealthy`, log says `is degraded` | A background task keeps crashing or hanging; the log names its cause. See [In-process supervision](../configuration/watchdog.md#in-process-supervision). | Fix the reported cause; degraded tasks retry every 5 minutes, but a task that cannot be cancelled must end before its restart. The container turns healthy after recovery. |
| Exits after repeated restarts, with the status of the last daemon failure (usually `1`) | The daemon failed `WATCHDOG_MAX_RESTARTS` times in a row. | Read the last error in the log and fix its cause. |

## No measurements arrive

Check the following in order:

1. The FRITZ!Box host and credentials are correct and reachable from the container.
2. The configured database host resolves from the container. In the bundled QuestDB example it is
   `questdb`; the InfluxDB Compose examples require an existing endpoint and network connection.
3. The database, bucket, organization, or table permissions allow writes.
4. TLS settings match the endpoint and certificate trust.
5. The measurement/table name includes the sanitized FRITZ!Box serial when available.

## Single failed FRITZ!Box requests

A timeout, dropped connection, or exceeded request deadline on one service request is logged at
`DEBUG` only. The daemon retries that service with backoff in a later cycle. After 3 consecutive
failures of the same service, one `WARNING` names the service and the last error and repeats at most
every 5 minutes while the failure persists. When the service answers again, a single `INFO` line
reports the recovery. HTTP status errors, rejected credentials, oversized responses, and parser
errors are not transient and keep being logged as errors.

During shutdown, the daemon waits for in-flight requests only within its drain deadline. A request
that fails later is reported by exception type without printing its response contents.

## Repeated backend warnings

The writer retries transient HTTP failures with backoff. Repeated warnings usually indicate
reachability, TLS, authentication, or capacity problems. Persistent failures can eventually fill the
bounded buffer and drop the oldest data. Retry rules are listed in
[InfluxDB](../storage/influxdb.md#retention-and-writes).

## Speedtest results are missing

A speedtest runs only while `SPEEDTEST_ENABLED` is `true` (default) and the FRITZ!Box reports the
line as up. The host or container needs outbound HTTPS access to the LibreSpeed server list and its
servers. A successful run logs `Speedtest (<trigger>): download ...`.

| Log message | Meaning and action |
| --- | --- |
| `Speedtest failed: librespeed-cli not found in trusted locations` | Only outside the container image: install `librespeed-cli` in `/usr/bin` or `/usr/local/bin`, not writable by group or others, or set `SPEEDTEST_ENABLED=false`. |
| `Speedtest failed: librespeed-cli exited with code <n>` or `... process timeout` | Check outbound HTTPS, DNS and proxy or firewall rules. |
| `Speedtest failed: Incomplete speed measurement ...` | The server returned no usable result. The next attempt follows automatically. |
| `Speedtest postponed: ...` | Another run is active or has just finished. No action is needed. |

A failed or postponed run is repeated after 15 minutes or after the next reconnect. The dashboard
panels show the last 7 days, so they stay empty without a successful run in that time.

## Public address is missing or out of date

The daemon asks public echo services over HTTPS and DNS; outbound access to them is required.
Failures are logged as `WARNING`, and the last known address is kept. A change that the FRITZ!Box
does not report is noticed only after the next reconnect or restart. Docker networks without an
IPv6 route report IPv4 only. See [Public IP and speedtest](../configuration/data-model.md#public-ip-and-speedtest).

## Grafana shows no data

Confirm the datasource type and UID mapping, then use the actual serial-derived measurement name.
The supplied dashboards do not invent data or query a fixed `fritzbox` name after a serial has
been detected.

## FRITZ!Box data is missing

Web interface data is not collected for FRITZ!OS versions below 7. Some services are model- or firmware-
dependent. Look for service-specific warnings and compare the observed cadence with
[Polling and data model](../configuration/data-model.md).
