# Polling and data model

fritzFluxDB polls the FRITZ!Box services independently and writes the measurements to the selected
database. The writer buffers measurements and retries transient HTTP failures with exponential
backoff; the rules are in [InfluxDB](../storage/influxdb.md#retention-and-writes).

## Collection cadence

| Data family | Built-in cadence |
| --- | --- |
| TR-064 service data | 60 seconds |
| Web interface and smart home data | 60 seconds |
| Active network hosts and connection details | 10 minutes |
| System statistics | 150 seconds |
| FRITZ!Box log/call data | 60 seconds |

`FRITZBOX_REQUEST_INTERVAL` is a lower bound for requests. It can slow a service down but never
overrides a longer service-specific interval.

## Measurement and table names

The default base name is `fritzbox`. Once the FRITZ!Box serial is available, the daemon uses
`fritzbox_<serial>` after replacing non-alphanumeric characters with underscores. This keeps data
from replaced hardware separated while preserving history for the same box.

The same logical name is an InfluxDB measurement. QuestDB stores it in the tables
`<name>_metrics` and `<name>_events`. The supplied dashboards use a
configurable measurement variable because the serial-specific name is discovered at runtime.

Home-automation series use the FRITZ!Box AIN as the `id` tag and keep the device name for display.
VPN series include the router-provided connection ID when available. If the router omits that ID,
the name and VPN type remain the available identifiers, so duplicate names cannot be distinguished.

## Metric units

`energy_consumption` is the FRITZ!Box Energy Monitor's current percentage (`actPerc`) for each
component, relative to its maximum operating load. It is not a power reading in watts; an unused
component can legitimately report `0%`.

`dsl_line_length` forwards the integer `lineLength` reported by the FRITZ!Box's DSL overview.
The daemon does not calculate or calibrate a cable distance from it.

`systemuptime` and `linkuptime` are reported in seconds. The dashboards display them as days,
hours, minutes, and seconds instead of accumulating hours beyond 24.

## WAN connection monitoring

The daemon reads the WAN status and uptime every 60 seconds. It logs an outage when the router
reports a disconnected or disconnecting status, including the router's last connection error where
available, and logs the recovery when the status is `Connected` again. When a DSL session approaches
24 hours, it logs one estimate of the possible renewal time. The estimate does not prove that the
provider will disconnect the line. A database write error alone does not indicate a WAN outage.

### WAN interruption causes

A separate light poll (`FRITZBOX_WAN_WATCH_INTERVAL`, default 5 seconds) classifies an interruption
while it happens, because the FRITZ!Box stays reachable on the LAN. The log shows
`cause not yet known` at first detection, then `cause: <cause> (<confidence>)` once it is refined,
and `ended after <n> s` with cause, confidence, and evidence at the end.

| Cause | Confidence | Evidence |
| --- | --- | --- |
| `router_restart` | `confirmed` | The router uptime decreased. |
| `router_restart` | `probable` | The derived router start time moved forward, but the counter did not decrease. |
| `dsl_sync_loss` | `confirmed` | A poll during the interruption reported the DSL sync as lost. |
| `planned_disconnect` | `probable` | The router reported a new `ERROR_FORCED_DISCONNECT` as its last connection error. |
| `planned_disconnect` | `probable` | DSL sync stayed up, the WAN status was seen as down, and the disconnect fits the forced-disconnect window. |
| `ppp_interruption` | `probable` | DSL sync stayed up and the WAN status was seen as down, with no window match. |
| `unknown` | `unknown` | Anything else: non-DSL link, DSL data unavailable, or an interruption seen only through a start-time shift. |

The forced-disconnect window is the daily reconnect time configured in the FRITZ!Box (DSL only).
Without a usable window, the daemon logs once that it falls back to the session length: a disconnect
about 24 hours (plus or minus 15 minutes) after the session began counts as planned. The router log
text is not used as evidence. The definition of `NewLastConnectionError` is in the
[TR-064 WAN PPP Connection specification (v16)](../assets/TR-064_WAN_PPP_Connection_v16.pdf).

When an interruption ends, the daemon writes three fields once, with the timestamp of the closing
observation:

| Field | Content |
| --- | --- |
| `wan_interruption_cause` | Cause from the table above (text). |
| `wan_interruption_confidence` | `confirmed`, `probable`, or `unknown` (text). |
| `wan_interruption_duration` | Duration in seconds, at poll resolution. Omitted when the outage lies in a longer observation gap. |

QuestDB stores them in the table `<name>_metrics`; InfluxDB needs no extra setup.

Limits:

- A connected WAN with unreachable internet is not detected. There is no active reachability check.
- An interruption shorter than the poll interval usually stays `unknown`. A DSL resync shorter than
  the interval may appear as `ppp_interruption`.
- If the FRITZ!Box keeps reporting `ERROR_FORCED_DISCONNECT` after the disconnect, later disconnects
  are not new and fall to the remaining rules.
- The hour window relies on the clock of the FRITZ!Box. A wrong box clock limits the result to
  `probable`.
- If a DSL action is not available on your model, DSL interruptions stay `unknown`.

## Public IP and speedtest

Both use the FRITZ!Box only as the trigger; the address and the bandwidth are measured from the host
or container that runs fritzfluxdb, so its traffic must leave through the monitored line.

The public IPv4 and IPv6 address is looked up at start, after a WAN interruption and when the
FRITZ!Box reports another external address or IPv6 prefix. If no address can be determined, the
lookup is repeated at `FRITZBOX_REQUEST_INTERVAL`. The lookup asks public echo services (Cloudflare,
ipify, icanhazip, OpenDNS and Google DNS). A change that the FRITZ!Box does not report, for example
a new address of a carrier-grade NAT or a VPN exit, is not noticed until the next signal. Docker
networks without an IPv6 route report IPv4 only.

A speedtest runs 30 seconds after start and after every WAN interruption, and at the latest
`SPEEDTEST_MAX_INTERVAL_HOURS` after the previous successful one. It does not run while the
FRITZ!Box reports the line as down. It uses `librespeed-cli`, which the container image includes,
and measures against the nearest server of the public LibreSpeed server list over HTTPS. Each run
loads the line for about 8 seconds in each direction, so it uses a noticeable amount of data on fast
or metered lines. Set `SPEEDTEST_ENABLED=false` to turn it off.

A failed run stores nothing. The log shows `Speedtest failed: <reason>`, and the run is repeated
after 15 minutes or after the next reconnect (see
[Troubleshooting](../monitoring/troubleshooting.md#speedtest-results-are-missing)).

Each address change and each successful speedtest is one event with a `log_entry` text, so it also
appears in the log dashboards. `log_type` is `public_ip` or `speedtest`:

| Field | Content |
| --- | --- |
| `public_ip_address` / `public_ip_previous` | New and previous address (text). The previous one is omitted for the first lookup after a start. |
| `speedtest_download_mbit` / `speedtest_upload_mbit` | Bandwidth in Mbit/s. |
| `speedtest_ping_ms` / `speedtest_jitter_ms` | Latency in milliseconds. |
| `speedtest_server` | Name of the measurement server. |
| `speedtest_trigger` | `startup`, `wan_restored` or `interval`. |

QuestDB stores them in `<name>_events` with the retention of `QUESTDB_DATA_RETENTION_DAYS`; they are
not downsampled. InfluxDB needs no extra setup.

## Startup preflight

Before the first measurement is polled, fritzFluxDB checks the FRITZ!Box and the database. A
rejected setting stops the daemon with exit status `78`. A device that is only unreachable is
retried and never causes `78`.

| Counterpart | Checked by | Exit `78` | Retried (exit `1` on failure) |
| --- | --- | --- | --- |
| FRITZ!Box TR-064 | `DeviceInfo` query | HTTP 401 (wrong credentials); TR-064 switched off | Box unreachable |
| FRITZ!Box web interface (FRITZ!OS 7 and newer) | Login | Rejected credentials | Login block (`BlockTime`), unreachable |
| InfluxDB v1 / v2 | Empty write request (stores nothing) | HTTP 401/403; HTTP 404 (database, organization or bucket missing) | Unreachable |
| QuestDB | `SELECT build();` | HTTP 401/403; version older than 10 | Unreachable |

TR-064 is switched off when the FRITZ!Box offers no TR-064 description. Enable it under
**Home Network > Network > Network Settings > Allow access for applications**. The same 401/403/404
answers from the database during operation also stop the daemon with `78`.

During operation, the daemon stops with `78` after 3 consecutive rejected FRITZ!Box logins, at most
one attempt every 30 seconds. A successful login or a network error resets the count, so a box that
restarts does not end the daemon. A login block (`BlockTime`) is waited out, for at most 1 hour, and
neither counts nor resets the count.

If the FRITZ!Box user lacks the rights for some actions, the daemon logs a warning that names the
cause, backs off for those services, and checks again after 15 minutes.

## Failure and shutdown behaviour

- A missing or invalid configuration, rejected credentials and a missing database target return
  exit status `78`; the watchdog parks instead of retrying (see [Watchdog](watchdog.md)).
- Transient backend failures are retried and logged with connection-loss/recovery messages.
- On `SIGINT`, `SIGTERM`, or `SIGHUP`, producers stop first (waiting at most 5 seconds for running
  FRITZ!Box requests), the measurement queue drains for up to 10 seconds, and the writer then closes.
- A full buffer drops the oldest measurements so the daemon remains bounded in memory.
