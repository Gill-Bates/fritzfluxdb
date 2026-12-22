---
hide:
  - navigation
---

# fritzFluxDB { .hero-title }

<div class="hero" markdown>

<img src="https://raw.githubusercontent.com/Gill-Bates/fritzfluxdb/refs/heads/main/.github/img/fritz_logo.svg" alt="fritzFluxDB" class="hero__logo" width="350">

<p class="hero__tagline">
fritzFluxDB is a lightweight, container-friendly daemon that collects metrics from a
FRITZ!Box and writes them to InfluxDB v1, InfluxDB v2, or QuestDB. It also exposes call logs,
router logs, VPN data, network hosts, connection information, system statistics, and supported
smart-home metrics to the selected time-series backend. It also records public IP changes and
speedtest results.
</p>

[Get started](getting-started/installation.md){ .md-button .md-button--primary }
[View on GitHub](https://github.com/Gill-Bates/fritzfluxdb){ .md-button }

</div>

!!! tip "QuestDB is the recommended backend"
    InfluxDB v1 and v2 remain supported. See [Backend overview](storage/overview.md) for the reasons.

## Start here

The recommended deployment is Docker Compose with QuestDB. Create `.env` from the basic template
and the QuestDB template, then edit it with your FRITZ!Box values:

```bash
test -e .env || cat .env.example .env.questdb.example > .env
```

For InfluxDB, use `.env.influxdb.example` instead. Template and Compose file per backend are listed
in [Docker Compose](getting-started/docker.md); the backends are compared in
[Backend overview](storage/overview.md).

!!! warning "Credentials stay local"
    The examples in this documentation use placeholders only. Keep `.env`, tokens, passwords,
    and exported database credentials outside Git and never paste them into issue reports.

## How the data flows

```mermaid
flowchart LR
    B["FRITZ!Box"]
    F["fritzFluxDB"]
    D["InfluxDB v1/v2<br/>or QuestDB"]
    G["Grafana"]
    F -->|"polls"| B
    F -->|"writes"| D
    G -->|"reads"| D
```

*fritzFluxDB polls the FRITZ!Box and writes the measurements to InfluxDB or QuestDB. Grafana reads them from there.*

The container restarts the daemon after temporary failures and stops retrying when the configuration
is wrong (see [Docker watchdog](configuration/watchdog.md)).

## Documentation map

| Page | Content |
| --- | --- |
| [Installation](getting-started/installation.md) | Prerequisites, first start, and updates |
| [Docker Compose](getting-started/docker.md) | Compose files and `.env` per backend |
| [Environment variables](configuration/environment.md) | Runtime configuration |
| [Polling and data model](configuration/data-model.md) | Collection cadence and measurement naming |
| [Docker watchdog](configuration/watchdog.md) | Restart behaviour and exit codes |
| [InfluxDB](storage/influxdb.md), [QuestDB](storage/questdb.md) | Backend-specific setup |
| [Grafana dashboards](monitoring/grafana.md) | Import and datasource requirements |
| [Troubleshooting](monitoring/troubleshooting.md) | Symptoms and fixes |

The [changelog](changelog.md) lists the released versions and their notes.
The project is independent open source software and is not affiliated with FRITZ.com GmbH, Alt-Moabit 95, 10559 Berlin.
