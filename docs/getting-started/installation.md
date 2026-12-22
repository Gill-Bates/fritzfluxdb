# Installation

Run fritzFluxDB as a container with Docker Compose and see the first measurements in your database.

## Prerequisites

- A FRITZ!Box reachable from the host that runs the container.
- Docker Engine with Docker Compose.
- A Grafana instance, if you want to use the supplied dashboards.
- **Allow access for applications** enabled in the FRITZ!Box under
  **Home Network > Network > Network Settings**. Without it the daemon stops at startup with exit
  code `78`.

Data from the FRITZ!Box web interface (call list, router log, VPN, network hosts, system statistics)
is collected only on FRITZ!OS 7 and newer.

## Install

1. Choose a [backend](../storage/overview.md). QuestDB is recommended.
2. Create `.env` from the basic template and the template of your backend:

    ```bash
    test -e .env || cat .env.example .env.questdb.example > .env
    ```

    For InfluxDB, use `.env.influxdb.example` instead.

3. Enter your FRITZ!Box and, for InfluxDB, your database settings in `.env`. The
   [environment variables](../configuration/environment.md) page lists every option.
4. Start the container with the Compose file of your backend:

    ```bash
    docker compose -f docker/docker-compose.questdb.yml up -d
    ```

    The [Docker Compose](docker.md) page lists the file for each backend.

!!! note "Traffic beyond the FRITZ!Box"
    By default fritzFluxDB also runs speedtests, which use bandwidth on your line, and asks public
    services for your public IP address. To turn this off, set `SPEEDTEST_ENABLED=false` or
    `PUBLIC_IP_ENABLED=false`, see [Public IP and speedtest](../configuration/data-model.md#public-ip-and-speedtest).

## Verify

Follow the log until the daemon reports a connection to the FRITZ!Box and to the database:

```bash
docker compose -f docker/docker-compose.questdb.yml logs -f fritzfluxdb
```

Then check that new data arrives in your database. The measurement or table name contains the
FRITZ!Box serial number (see [Polling and data model](../configuration/data-model.md#measurement-and-table-names)).
If nothing arrives, see [Troubleshooting](../monitoring/troubleshooting.md).

## Update

Read the [changelog](../changelog.md) first, then pull the new image and recreate the container.
The database volume stays in place.

```bash
docker compose -f docker/docker-compose.questdb.yml pull
docker compose -f docker/docker-compose.questdb.yml up -d
```

## Next steps

- Import the [Grafana dashboards](../monitoring/grafana.md).
- Adjust the [configuration](../configuration/environment.md).
