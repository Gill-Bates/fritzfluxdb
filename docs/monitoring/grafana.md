# Grafana dashboards

The repository ships importable dashboards under `utils/grafana/`:

| Directory | Backend | Dashboards |
| --- | --- | --- |
| `influx1_dashboards/` | InfluxDB v1 | System, call logs, router logs |
| `influx2_dashboards/` | InfluxDB v2 | System, call logs, router logs, home automation |
| `questdb_dashboards/` | QuestDB | System, call logs, router logs, home automation |

## Import workflow

1. Create a Grafana datasource for the selected backend.
2. Import the JSON files from the matching directory.
3. Map the dashboard datasource variable to the datasource where prompted:
   `DS_INFLUXDB` for InfluxDB exports or `DS_QUESTDB` for QuestDB exports.
4. Set the measurement variable to the serial-derived name, for example
   `fritzbox_<sanitized-serial>`.
5. Select a time range after the first successful collection cycle.

The InfluxDB dashboards use the datasource type `influxdb`; the QuestDB dashboards use the official
QuestDB datasource.

The QuestDB dashboards read the tables `fritzbox_<serial>_metrics` and
`fritzbox_<serial>_events` (see [QuestDB](../storage/questdb.md#table-names)).

## Dashboard coverage

- System: CPU, memory, uptime, temperatures, connection, traffic and speedtest. The Speedtest section
  shows download, upload, ping, jitter, time, server and trigger of the last run, and the history of
  bandwidth and latency. Its panels always cover the last 7 days, as their header says. If they are empty,
  see [Speedtest results are missing](troubleshooting.md#speedtest-results-are-missing).
- Call logs: incoming and outgoing telephone entries.
- Router logs: FRITZ!Box log entries grouped by log type.
- Home automation: supported temperature, heating, battery, and device-state metrics.

If a dashboard is empty, verify the datasource, time range, measurement/table variable, and that
the matching collector is supported by the FRITZ!Box model and firmware.
