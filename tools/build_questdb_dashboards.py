#!/usr/bin/env python3
#
# tools/build_questdb_dashboards.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""
Generates QuestDB (official QuestDB datasource) Grafana dashboards
from the influx2 source dashboards.

Usage:  python3 tools/build_questdb_dashboards.py
"""

import copy
import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

# The app package is importable only after REPO_ROOT is on sys.path.
from app.influxdb.config import (  # noqa: E402
    QUESTDB_DOWNSAMPLING_DISABLED_PROFILE,
    QUESTDB_DOWNSAMPLING_PROFILES,
    QUESTDB_DOWNSAMPLING_SCHEMA_VERSION,
    QUESTDB_DOWNSAMPLING_STATE_TABLE,
)
from app.influxdb.handler import (  # noqa: E402
    QUESTDB_COUNTER_METRICS,
    QUESTDB_GAUGE_METRICS,
    QUESTDB_METRICS_TABLE_SUFFIX,
    questdb_events_table_name,
    questdb_metrics_table_name,
    questdb_rollup_group,
    questdb_rollup_view_prefix,
)

DS_VAR = "${DS_QUESTDB}"
DS_TYPE = "questdb-questdb-datasource"
DS_NAME = "QuestDB"
FORMAT_TIMESERIES = 0
FORMAT_TABLE = 1
# `${measurement}` is the box name (`fritzbox_<serial>`); both tables derive from it.
MEASUREMENT = questdb_metrics_table_name("${measurement}")
EVENTS = questdb_events_table_name("${measurement}")
TF = "$__timeFilter(timestamp)"
SAMPLE_BY = "$__sampleByInterval"
LOG_TYPE = "^${log_type:regex}$"
# Only metrics tables are listed: events tables and rollup views end in another suffix.
TABLES_QUERY = (
    f"SELECT left(table_name, length(table_name) - {len(QUESTDB_METRICS_TABLE_SUFFIX)}) "
    "FROM tables() "
    "WHERE table_name LIKE 'fritzbox%' "
    f"AND table_name LIKE '%{QUESTDB_METRICS_TABLE_SUFFIX}' "
    "ORDER BY table_name"
)
BOX_FILTER = "box ~ '^${boxtag:regex}$'"
BOXES_QUERY = (
    f"SELECT DISTINCT box\n"
    f"FROM {MEASUREMENT}\n"
    f"WHERE {TF}\n"
    f"  AND box IS NOT NULL\n"
    f"ORDER BY box"
)


def ds():
    return {"type": DS_TYPE, "uid": DS_VAR}


def grafana_format(fmt):
    return FORMAT_TABLE if fmt == "table" else FORMAT_TIMESERIES


def target(query, ref="A", fmt="time_series"):
    selected_format = grafana_format(fmt)
    return {
        "datasource": ds(),
        "format": selected_format,
        "queryType": "sql",
        "rawSql": query,
        "refId": ref,
        "selectedFormat": selected_format,
    }


def unmapped_target_error(dashboard, panel_id, ref):
    """A panel target without a QuestDB query would silently render an empty panel."""
    return SystemExit(
        f"{dashboard}: no QuestDB query mapped for panel {panel_id} target '{ref}'. "
        "Add it to the query table or list it in SKIP_REFS."
    )


def target_table(query, ref="A"):
    return target(query, ref, "table")


def rollup_view_prefix(profile):
    # The handler's own naming function keeps dashboards and app on one view-name format;
    # routed_source() appends the per-metric group suffix.
    return questdb_rollup_view_prefix(MEASUREMENT, profile)


def hidden_query_variable(name, label, query, refresh, value):
    """A Grafana query variable that the dashboard user never sees or edits."""
    return {
        "current": {"selected": False, "text": value, "value": value},
        "datasource": ds(),
        "definition": query,
        "hide": 2,
        "includeAll": False,
        "label": label,
        "multi": False,
        "name": name,
        "options": [],
        "query": query,
        "refresh": refresh,
        "sort": 0,
        "type": "query",
    }


def downsampling_status_condition():
    profiles = []
    for profile_name, profile in QUESTDB_DOWNSAMPLING_PROFILES.items():
        profiles.append(
            f"(profile = '{profile_name}' AND raw_days > 0 "
            f"AND raw_days <= {profile.raw_retention_days} "
            f"AND rollup_interval = '{profile.rollup_interval}' "
            f"AND rollup_view = '{rollup_view_prefix(profile)}')"
        )
    return (
        f"enabled = true AND schema_version = {QUESTDB_DOWNSAMPLING_SCHEMA_VERSION}\n"
        f"    AND ({' OR '.join(profiles)})"
    )


def downsampling_status_variable(name, expression, default_sql, default_value):
    condition = downsampling_status_condition()
    query = (
        "SELECT CASE\n"
        f"  WHEN {condition} THEN {expression}\n"
        f"  ELSE {default_sql} END\n"
        f"FROM \"{QUESTDB_DOWNSAMPLING_STATE_TABLE}\"\n"
        f"WHERE measurement = '{MEASUREMENT}'\n"
        "LATEST ON timestamp PARTITION BY measurement"
    )
    return hidden_query_variable(name, name.replace("_", " ").title(), query, 1, default_value)


def downsampling_profile_variable():
    disabled = f"'{QUESTDB_DOWNSAMPLING_DISABLED_PROFILE}'"
    return downsampling_status_variable(
        "downsampling_profile",
        "profile",
        disabled,
        QUESTDB_DOWNSAMPLING_DISABLED_PROFILE,
    )


def downsampling_raw_days_variable():
    return downsampling_status_variable("downsampling_raw_days", "raw_days", "0", "0")


def source_variable(name, requested_from="$__fromTime"):
    raw_days = "${downsampling_raw_days:raw}"
    # The rollup source is the view-name prefix; routed_source() appends the metric's group.
    prefix_case = " ".join(
        f"WHEN '${{downsampling_profile:raw}}' = '{profile_name}' THEN '{rollup_view_prefix(profile)}'"
        for profile_name, profile in QUESTDB_DOWNSAMPLING_PROFILES.items()
    )
    query = (
        "SELECT source\n"
        "FROM (\n"
        f"  SELECT CASE {prefix_case} END AS source, 0 AS priority\n"
        "  FROM tables()\n"
        "  WHERE ("
        + "\n      OR ".join(
            f"('${{downsampling_profile:raw}}' = '{profile_name}' "
            f"AND {requested_from} < dateadd('d', -{raw_days}, now()) "
            f"AND table_name LIKE '{rollup_view_prefix(profile)}_g%_v{QUESTDB_DOWNSAMPLING_SCHEMA_VERSION}')"
            for profile_name, profile in QUESTDB_DOWNSAMPLING_PROFILES.items()
        )
        + ")\n"
        "  UNION ALL\n"
        "  SELECT table_name AS source, 1 AS priority\n"
        "  FROM tables()\n"
        f"  WHERE table_name = '{MEASUREMENT}'\n"
        ")\n"
        "ORDER BY priority\n"
        "LIMIT 1"
    )
    return hidden_query_variable(name, name, query, 2, MEASUREMENT)


def routing_variables(name, requested_from="$__fromTime"):
    source = source_variable(name, requested_from)
    source_ref = f"${{{name}:raw}}"
    specs = (
        (f"{name}_gauge_sum_suffix", "'_sum'", "'/*raw*/'"),
        (f"{name}_gauge_count_suffix", "'_count'", "'/*raw*/'"),
        (f"{name}_gauge_count_aggregate", "'sum'", "'count'"),
        (f"{name}_counter_suffix", "'_last'", "'/*raw*/'"),
        # Raw mode comments the group number out: "fritzbox/*07*/" is the raw table.
        (f"{name}_group_open", "'_g'", "'/*'"),
        (f"{name}_group_close", f"'_v{QUESTDB_DOWNSAMPLING_SCHEMA_VERSION}'", "'*/'"),
    )
    variables = [source]
    for variable_name, rollup_value, raw_value in specs:
        query = (
            f"SELECT CASE WHEN '{source_ref}' LIKE '%_rollup_%' "
            f"THEN {rollup_value} ELSE {raw_value} END"
        )
        variables.append(hidden_query_variable(variable_name, variable_name, query, 2, ""))
    return variables


def gauge_avg(field, source_var="metric_source"):
    if field not in QUESTDB_GAUGE_METRICS:
        raise ValueError(f"QuestDB rollup does not classify '{field}' as a gauge")
    return (
        f"sum({field}${{{source_var}_gauge_sum_suffix:raw}}) / "
        f"${{{source_var}_gauge_count_aggregate:raw}}"
        f"({field}${{{source_var}_gauge_count_suffix:raw}})"
    )


def routed_field(field, source_var, kind):
    expected_metrics = QUESTDB_COUNTER_METRICS if kind == "counter" else QUESTDB_GAUGE_METRICS
    if field not in expected_metrics:
        raise ValueError(f"QuestDB rollup does not provide '{field}' as {kind}")
    return f"{field}${{{source_var}_{kind}_suffix:raw}}"


def routed_source(field, source_var):
    """FROM target for a metric: its group view in rollup mode, the raw table otherwise."""
    group = questdb_rollup_group(field)
    return (
        f"${{{source_var}:raw}}${{{source_var}_group_open:raw}}"
        f"{group:02d}${{{source_var}_group_close:raw}}"
    )


def split_by_group(items, field_of):
    """Items per rollup group, in first-seen group order."""
    groups = {}
    for item in items:
        groups.setdefault(questdb_rollup_group(field_of(item)), []).append(item)
    return list(groups.values())


def union_by_time(parts, aliases, time_alias="time"):
    """Merge per-group queries on their time column; each part is (sql, own_aliases).

    A UNION ALL plus GROUP BY emulates a full outer join: no bucket is lost when the
    groups hold different rows, and the views need no common key.
    """
    if len(parts) == 1:
        return parts[0][0]
    selects = []
    for sql, own in parts:
        columns = ", ".join(
            f'CAST("{alias}" AS DOUBLE) AS "{alias}"' if alias in own
            else f'CAST(NULL AS DOUBLE) AS "{alias}"'
            for alias in aliases
        )
        selects.append(f"SELECT {time_alias}, {columns} FROM (\n{sql}\n)")
    maxima = ", ".join(f'max("{alias}") AS "{alias}"' for alias in aliases)
    return (
        f"SELECT {time_alias}, {maxima}\nFROM (\n" + "\nUNION ALL\n".join(selects) + "\n)\n"
        f"GROUP BY {time_alias}\nORDER BY {time_alias}"
    )


def ts_last(field, alias=None, present_if=None):
    a = alias or field
    return (
        f"SELECT timestamp AS time, {field} AS \"{a}\"\n"
        f"FROM {MEASUREMENT}\n"
        f"WHERE {TF}\n"
        f"  AND {BOX_FILTER}\n"
        f"  AND {present_if or field} IS NOT NULL\n"
        f"ORDER BY timestamp DESC\nLIMIT 1"
    )


def ts_agg_items(items, source_var="metric_source"):
    """items: (field, alias, scale) tuples; scale is an SQL suffix such as '*8' or ''."""
    parts = []
    for group_items in split_by_group(items, lambda item: item[0]):
        cols = ",\n  ".join(
            f'{gauge_avg(f, source_var)}{scale} AS "{alias}"' for f, alias, scale in group_items
        )
        null_check = " OR ".join(
            f"{routed_field(f, source_var, 'gauge_sum')} IS NOT NULL" for f, _, _ in group_items
        )
        sql = (
            f"SELECT timestamp AS time,\n  {cols}\n"
            f"FROM {routed_source(group_items[0][0], source_var)}\n"
            f"WHERE {TF}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND ({null_check})\n"
            f"SAMPLE BY {SAMPLE_BY} ALIGN TO CALENDAR"
        )
        own = {alias for _, alias, _ in group_items}
        parts.append((sql, own))
    return union_by_time(parts, [alias for _, alias, _ in items])


def ts_agg(*fields, source_var="metric_source"):
    return ts_agg_items([(f, f, "") for f in fields], source_var)


# Legend label of a home-automation device: the AIN keeps equal or empty names apart.
DEVICE_LABEL = "(CASE WHEN name IS NULL THEN id ELSE name || ' (' || id || ')' END)"
DEVICE_DISPLAY = "coalesce(name, id)"
def ts_agg_by_name(
    field,
    alias,
    aggregate="avg",
    *,
    value_expr=None,
    extra_filter=None,
    metric_expr=None,
    source_var="metric_source",
    routed=True,
):
    # A routed query always averages the rollup's sum/count; aggregate applies to raw queries only.
    source = routed_source(field, source_var) if routed else MEASUREMENT
    expr = gauge_avg(field, source_var) if routed else f"{aggregate}({value_expr or field})"
    field_check = routed_field(field, source_var, "gauge_sum") if routed else field
    filters = [
        f"{TF}",
        BOX_FILTER,
        "id IS NOT NULL",
        f"{field_check} IS NOT NULL",
    ]
    if extra_filter:
        filters.append(extra_filter)
    where_clause = "\n  AND ".join(filters)
    if metric_expr:
        sql = (
            f"SELECT timestamp AS time, {metric_expr} AS metric, {expr} AS value\n"
            f"FROM {source}\n"
            f"WHERE {where_clause}\n"
            f"SAMPLE BY {SAMPLE_BY} ALIGN TO CALENDAR"
        )
    else:
        sql = (
            f"SELECT timestamp AS time, id, name, {expr} AS \"{alias}\"\n"
            f"FROM {source}\n"
            f"WHERE {where_clause}\n"
            f"SAMPLE BY {SAMPLE_BY} ALIGN TO CALENDAR"
        )
    return sql


def ts_counter_last_by_name(field, alias, *, metric_expr=DEVICE_LABEL, source_var="metric_source"):
    routed = routed_field(field, source_var, "counter")
    sql = (
        f"SELECT timestamp AS time, {metric_expr} AS metric, last({routed}) AS \"{alias}\"\n"
        f"FROM {routed_source(field, source_var)}\n"
        f"WHERE {TF}\n"
        f"  AND {BOX_FILTER}\n"
        f"  AND id IS NOT NULL\n"
        f"  AND {routed} IS NOT NULL\n"
        f"SAMPLE BY {SAMPLE_BY} ALIGN TO CALENDAR"
    )
    return sql


def counter_delta_series(fields, aliases, *, time_alias="time", **kwargs):
    """One delta query per rollup group, merged on the time column."""
    pairs = list(zip(fields, aliases, strict=True))
    parts = []
    for group_pairs in split_by_group(pairs, lambda pair: pair[0]):
        group_fields = [f for f, _ in group_pairs]
        group_aliases = [a for _, a in group_pairs]
        sql = _counter_delta_part(group_fields, group_aliases, time_alias=time_alias, **kwargs)
        own = set(group_aliases)
        parts.append((sql, own))
    return union_by_time(parts, list(aliases), time_alias)


def _counter_delta_part(
    fields,
    aliases,
    *,
    time_filter=TF,
    sample_by=SAMPLE_BY,
    time_alias="time",
    source_var="metric_source",
):
    routed_fields = [routed_field(field, source_var, "counter") for field in fields]
    # IGNORE NULLS: counters may sit on different rows, so each needs its own last non-NULL value.
    lag_cols = [
        f"lag({routed}) IGNORE NULLS OVER (PARTITION BY box ORDER BY timestamp) AS previous_{field}"
        for field, routed in zip(fields, routed_fields, strict=True)
    ]
    delta_cols = [
        (
            f"CASE WHEN previous_{field} IS NULL THEN 0\n"
            f"      WHEN {routed} >= previous_{field} THEN {routed} - previous_{field}\n"
            f"      ELSE 0 END AS {field}_delta"
        )
        for field, routed in zip(fields, routed_fields, strict=True)
    ]
    sum_cols = ",\n  ".join(
        f'sum({field}_delta) AS "{alias}"'
        for field, alias in zip(fields, aliases, strict=True)
    )
    field_checks = " OR ".join(f"{field} IS NOT NULL" for field in routed_fields)
    return (
        f"SELECT timestamp AS {time_alias},\n  {sum_cols}\n"
        f"FROM (\n"
        f"  SELECT timestamp,\n    " + ",\n    ".join(delta_cols) + "\n"
        "  FROM (\n"
        "    SELECT timestamp, box, " + ", ".join(routed_fields + lag_cols) + "\n"
        f"    FROM {routed_source(fields[0], source_var)}\n"
        f"    WHERE {time_filter}\n"
        f"      AND {BOX_FILTER}\n"
        f"      AND ({field_checks})\n"
        f"  )\n"
        f")\n"
        f"SAMPLE BY {sample_by} ALIGN TO CALENDAR"
    )


def last_not_null(field, alias):
    return f'last_not_null({field}) AS "{alias}"'


def last_nonempty_text(field, alias):
    return f'last_not_null(CASE WHEN {field} = \'\' THEN NULL ELSE {field} END) AS "{alias}"'


# QuestDB BOOLEAN is never NULL (missing = false): check presence via a nullable same-row column.
def bool_text(field, alias, present_if=None):
    null_case = f"WHEN {present_if} IS NULL THEN NULL " if present_if else ""
    return f"last_not_null(CASE {null_case}WHEN {field} THEN 'True' ELSE 'False' END) AS \"{alias}\""


def current_rate(field, alias):
    return (
        f"SELECT sum({field}) * 8 AS \"{alias}\"\n"
        f"FROM (\n"
        f"  SELECT box, {field}\n"
        f"  FROM {MEASUREMENT}\n"
        f"  WHERE timestamp >= {ago('m', 5)}\n"
        f"    AND {BOX_FILTER}\n"
        f"    AND {field} IS NOT NULL\n"
        f"  LATEST ON timestamp PARTITION BY box\n"
        f")"
    )


def latest_by_name(field, alias, *, hours=12):
    return (
        f"SELECT {DEVICE_DISPLAY} AS \"Device\", {field} AS \"{alias}\"\n"
        f"FROM {MEASUREMENT}\n"
        f"WHERE timestamp >= {ago('h', hours)}\n"
        f"  AND {BOX_FILTER}\n"
        f"  AND id IS NOT NULL\n"
        f"  AND {field} IS NOT NULL\n"
        f"LATEST ON timestamp PARTITION BY box, id\n"
        f"ORDER BY name, id"
    )


def ago(unit, amount):
    return f"dateadd('{unit}', -{amount}, now())"


def wlan_info_select(prefix, band):
    return (
        f"SELECT * FROM (\n"
        f"  SELECT {last_not_null(f'{prefix}_ssid', 'Name')}, {last_not_null(f'{prefix}_status', 'Status')},\n"
        f"  {last_not_null(f'{prefix}_802_11_standard', 'Standard')}, {last_not_null(f'{prefix}_channel', 'Channel')},\n"
        f"  {last_not_null(f'{prefix}_associations', 'Clients')}, '{band}' AS \"Band\"\n"
        f"  FROM {MEASUREMENT}\n"
        f"  WHERE {TF}\n"
        f"    AND {BOX_FILTER}\n"
        f") WHERE \"Name\" IS NOT NULL OR \"Status\" IS NOT NULL OR \"Standard\" IS NOT NULL\n"
        f"  OR \"Channel\" IS NOT NULL OR \"Clients\" IS NOT NULL"
    )


def counter_delta_24h(field, alias, source_var="metric_source_1d"):
    routed = routed_field(field, source_var, "counter")
    return (
        f"SELECT timestamp AS time, sum(delta) OVER (ORDER BY timestamp) AS \"{alias}\"\n"
        f"FROM (\n"
        f"  SELECT timestamp,\n"
        f"    CASE WHEN previous_value IS NULL THEN 0\n"
        f"      WHEN {routed} >= previous_value THEN {routed} - previous_value\n"
        f"      ELSE 0\n"
        f"    END AS delta\n"
        f"  FROM (\n"
        f"    SELECT timestamp, {routed}, lag({routed}) OVER (PARTITION BY box ORDER BY timestamp) AS previous_value\n"
        f"    FROM {routed_source(field, source_var)}\n"
        f"    WHERE timestamp >= {ago('d', 1)}\n"
        f"      AND {BOX_FILTER}\n"
        f"      AND {routed} IS NOT NULL\n"
        f"  )\n"
        f")"
    )


def speedtest_query(fields, *, latest):
    """Speedtest event rows; `latest` keeps only the newest run, so all panels show the same one."""
    return (
        f"SELECT timestamp AS time, {', '.join(fields)}\n"
        f"FROM {EVENTS}\n"
        f"WHERE {TF}\n"
        f"  AND {BOX_FILTER}\n"
        f"  AND log_type = 'speedtest'\n"
        + ("ORDER BY timestamp DESC\nLIMIT 1" if latest else "ORDER BY timestamp")
    )


def patch_inputs(d):
    d["__inputs"] = [
        {"name": "DS_QUESTDB", "label": "QuestDB", "description": "",
         "type": "datasource", "pluginId": DS_TYPE, "pluginName": DS_NAME},
    ]
    d["__requires"] = [
        r for r in d.get("__requires", []) if r.get("id") not in ("influxdb", "postgres")
    ] + [{"type": "datasource", "id": DS_TYPE, "name": DS_NAME, "version": "1.0.0"}]


def patch_measurement_var(v, label="FritzBox"):
    v.update({
        "current": {"selected": False, "text": "", "value": ""},
        "datasource": ds(),
        "definition": TABLES_QUERY,
        "hide": 0,
        "includeAll": False,
        "label": label,
        "multi": False,
        "name": "measurement",
        "options": [],
        "query": TABLES_QUERY,
        "refresh": 1,
        "sort": 1,
        "type": "query",
    })


def patch_boxtag_var(v, *, include_all=True):
    current = (
        {"selected": True, "text": "All", "value": "$__all"}
        if include_all
        else {"selected": False, "text": "fritz.box", "value": "fritz.box"}
    )
    v.update({
        "current": current,
        "datasource": ds(),
        "definition": BOXES_QUERY,
        "hide": 0,
        "includeAll": include_all,
        "allValue": ".*" if include_all else "",
        "multi": False,
        "name": "boxtag",
        "options": [],
        "query": BOXES_QUERY,
        "refresh": 1,
        "regex": "",
        "sort": 1,
        "type": "query",
    })


def patch_timezone_var(v):
    q = (
        f"SELECT fritzfluxdb_setting_timezone\n"
        f"FROM {MEASUREMENT}\n"
        f"WHERE timestamp >= {ago('d', 2)}\n"
        f"  AND {BOX_FILTER}\n"
        f"  AND fritzfluxdb_setting_timezone IS NOT NULL\n"
        f"ORDER BY timestamp DESC LIMIT 1"
    )
    v.update({
        "current": {"selected": False, "text": "Europe/Berlin", "value": "Europe/Berlin"},
        "datasource": ds(),
        "definition": q,
        "hide": 0,
        "includeAll": False,
        "multi": False,
        "name": "timezone",
        "options": [],
        "query": q,
        "refresh": 1,
        "sort": 0,
        "type": "query",
    })


SYSTEM_QUERIES = {
    # Current UP/DOWN
    (47, "A"): (
        ts_agg_items([
            ("sendrate", "UP", "*8"),
            ("receiverate", "DOWN", "*8"),
            ("downstreammax", "DOWN Max", ""),
            ("downstream_dsl_sync_max", "DOWN DSL Sync", "*1000"),
            ("downstreamphysicalmax", "DOWN Physical Max", ""),
            ("upstreammax", "UP netto Max", ""),
            ("upstream_dsl_sync_max", "UP DSL Sync", "*1000"),
            ("upstreamphysicalmax", "UP Physical Max", ""),
        ]),
        "time_series",
    ),
    (47, "B"): (
        counter_delta_series(
            ["crc_errors", "errored_seconds", "severely_errored_seconds"],
            ["CRC Errors", "Errored Seconds", "Severely Errored Seconds"],
        ),
        "time_series",
    ),
    # Speedtest: last run and history
    (76, "A"): (speedtest_query(["speedtest_download_mbit"], latest=True), "table"),
    (77, "A"): (speedtest_query(["speedtest_upload_mbit"], latest=True), "table"),
    (78, "A"): (speedtest_query(["speedtest_ping_ms"], latest=True), "table"),
    (79, "A"): (speedtest_query(["speedtest_jitter_ms"], latest=True), "table"),
    (80, "A"): (speedtest_query(["speedtest_server", "speedtest_trigger"], latest=True), "table"),
    (81, "A"): (speedtest_query(["speedtest_download_mbit", "speedtest_upload_mbit"], latest=False), "time_series"),
    (82, "A"): (speedtest_query(["speedtest_ping_ms", "speedtest_jitter_ms"], latest=False), "time_series"),
    # Log entries (logs panel)
    (26, "A"): (
        (f"SELECT timestamp AS time, log_entry AS line, log_type\n"
            f"FROM {EVENTS}\n"
            f"WHERE {TF}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND log_entry IS NOT NULL\n"
            f"ORDER BY timestamp DESC LIMIT 5"),
        "time_series",
    ),
    # Stat / gauge panels – last value
    (10, "A"): (ts_last("upgrade_available", "Upgrade Available", present_if="update_state"), "table"),
    (9,  "A"): (ts_last("linkuptime", "Link Uptime (s)"), "table"),
    (11, "A"): (
        current_rate("receiverate", "receiverate"),
        "table",
    ),
    (12, "A"): (
        current_rate("sendrate", "sendrate"),
        "table",
    ),
    (30, "A"): (ts_last("cpu_temp", "CPU Temp (°C)"), "table"),
    (33, "A"): (ts_last("cpu_utilization", "CPU %"), "table"),
    (34, "A"): (
        (f"SELECT timestamp AS time,\n"
            f"  ram_usage_fixed AS \"RAM Fixed\", ram_usage_dynamic AS \"RAM Dynamic\"\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE {TF}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND (ram_usage_fixed IS NOT NULL OR ram_usage_dynamic IS NOT NULL)\n"
            f"ORDER BY timestamp DESC LIMIT 1"),
        "table",
    ),
    (37, "A"): (ts_last("num_active_host", "Active Hosts"), "table"),
    (13, "A"): (ts_last("systemuptime", "System Uptime (s)"), "table"),
    # 24-h up/download delta
    (16, "A"): (counter_delta_24h("totalbytessent", "Upload Last 24h"), "time_series"),
    (15, "A"): (counter_delta_24h("totalbytesreceived", "Download Last 24h"), "time_series"),
    # Daily traffic timeseries
    (2, "B"): (
        counter_delta_series(
            ["totalbytessent", "totalbytesreceived"],
            ["Upload", "Download"],
            time_filter=f"timestamp >= {ago('d', 7)}",
            sample_by="1d",
            source_var="metric_source_7d",
        ),
        "time_series",
    ),
    (17, "A"): (
        counter_delta_series(
            ["totalbytessent", "totalbytesreceived"],
            ["Upload", "Download"],
            source_var="metric_source_1d",
        ),
        "time_series",
    ),
    (14, "A"): (
        counter_delta_series(
            ["totalbytessent", "totalbytesreceived"],
            ["Upload", "Download"],
            time_filter=f"timestamp >= {ago('d', 7)}",
            sample_by="1d",
            time_alias="day",
            source_var="metric_source_7d",
        ),
        "table",
    ),
    (8, "A"): (
        (f"SELECT last(totalbytessent) AS \"Upload Since Connection\"\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('d', 1)}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND totalbytessent IS NOT NULL"),
        "table",
    ),
    (3, "A"): (
        (f"SELECT last(totalbytesreceived) AS \"Download Since Connection\"\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('d', 1)}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND totalbytesreceived IS NOT NULL"),
        "table",
    ),
    # WLAN
    (55, "A"): (ts_agg("wlan1_associations", "wlan2_associations", "wlan3_associations"), "time_series"),
    (56, "A"): (ts_agg("wlan1_channel", "wlan2_channel", "wlan3_channel"), "time_series"),
    (60, "A"): (
        (f"{wlan_info_select('wlan1', '2.4 GHz')}\n"
            f"UNION ALL\n"
            f"{wlan_info_select('wlan2', '5 GHz')}\n"
            f"UNION ALL\n"
            f"{wlan_info_select('wlan3', 'Guest')}"),
        "table",
    ),
    # System infos
    (45, "A"): (ts_agg("cpu_utilization"), "time_series"),
    (49, "A"): (ts_agg("ram_usage_fixed"), "time_series"),
    (49, "B"): (ts_agg("ram_usage_dynamic"), "time_series"),
    (49, "C"): (ts_agg("ram_usage_free"), "time_series"),
    (51, "A"): (ts_agg("cpu_temp"), "time_series"),
    (53, "A"): (
        (f"SELECT name AS \"Component\", energy_consumption AS \"Current (%)\"\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE {TF}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND name IS NOT NULL\n"
            f"  AND energy_consumption IS NOT NULL\n"
            f"LATEST ON timestamp PARTITION BY box, name\n"
            f"ORDER BY name"),
        "table",
    ),
    (20, "B"): (
        (f"SELECT {last_not_null('external_ip', 'IPv4')}, {last_not_null('external_ipv6', 'IPv6')},\n"
            f"  {last_not_null('ipv6_prefix', 'IPv6 Prefix')}, {last_not_null('ipv6_prefix_length', 'IPv6 Prefix Length')},\n"
            f"  {last_not_null('model', 'Model')}, {last_not_null('serialnumber', 'Serial')},\n"
            f"  {last_not_null('softwareversion', 'SW Version')}, {last_not_null('last_auth_error', 'Last Auth Error')},\n"
            f"  {last_nonempty_text('myfritz_host_name', 'MyFritz Hostname')}\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('d', 1)}\n"
            f"  AND {BOX_FILTER}"),
        "table",
    ),
    (74, "B"): (
        (f"SELECT {last_not_null('physicallinktype', 'Link Type')}, {last_not_null('dsl_line_length', 'Approx. DSL Length (m)')},\n"
            f"  {last_not_null('dsl_dslam_vendor', 'DSL DSLAM Vendor')}, {last_not_null('dsl_dslam_sw_version', 'DSL Model Version')},\n"
            f"  {last_not_null('dsl_line_mode', 'DSL Line Mode')}, {last_not_null('cable_cmts_vendor', 'Cable Vendor')},\n"
            f"  {last_not_null('cable_line_mode', 'Cable Line Mode')}, {last_not_null('cable_modem_version', 'Cable Modem Version')},\n"
            f"  {last_not_null('cable_num_ds_channels', 'Cable Downstream Channels')}, {last_not_null('cable_num_us_channels', 'Cable Upstream Channels')},\n"
            f"  {last_not_null('connection_status', 'IP Connection Status')}, {last_not_null('last_connection_error', 'Last Connection Error')},\n"
            f"  {last_not_null('remote_pop', 'Remote Pop')}, {last_not_null('physical_connection_status', 'Link Connection Status')}\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('d', 1)}\n"
            f"  AND {BOX_FILTER}"),
        "table",
    ),
    # VPN / DynDNS
    (64, "A"): (ts_agg("vpn_user_num_active"), "time_series"),
    (68, "A"): (
        (f"SELECT {last_not_null('vpn_type', 'VPN Type')}, {last_not_null('vpn_user_num_active', 'VPN User Active')}\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('d', 1)}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND (vpn_type IS NOT NULL OR vpn_user_num_active IS NOT NULL)"),
        "table",
    ),
    (62, "A"): (
        (f"SELECT {last_not_null('ddns_domain', 'Domain')},\n"
            f"  {bool_text('ddns_enabled', 'Enabled', present_if='ddns_provider_name')},\n"
            f"  {last_not_null('ddns_mode', 'Mode')}, {last_not_null('ddns_provider_name', 'Provider')},\n"
            f"  {last_not_null('ddns_status_ipv4', 'Status IPv4')}, {last_not_null('ddns_status_ipv6', 'Status IPv6')}\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('d', 1)}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND (ddns_domain IS NOT NULL OR ddns_mode IS NOT NULL\n"
            f"       OR ddns_provider_name IS NOT NULL OR ddns_status_ipv4 IS NOT NULL OR ddns_status_ipv6 IS NOT NULL)"),
        "table",
    ),
    (66, "A"): (
        (f"SELECT name AS \"Name\", vpn_type AS \"Type\",\n"
            f"  {bool_text('vpn_user_active', 'Active')}, {bool_text('vpn_user_connected', 'Connected')},\n"
            f"  {last_not_null('vpn_user_virtual_address', 'Virtual Address')}, {last_not_null('vpn_user_remote_address', 'Remote Address')}\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('d', 1)}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND name IS NOT NULL\n"
            f"  AND vpn_type IS NOT NULL\n"
            f"GROUP BY name, vpn_type\n"
            f"ORDER BY name"),
        "table",
    ),
    # Network hosts
    (72, "A"): (
        (f"SELECT timestamp AS time, active_hosts_name AS \"Name\",\n"
            f"  active_hosts_mac AS \"MAC\", active_hosts_ipv4 AS \"IPv4\",\n"
            f"  active_hosts_type AS \"Type\", active_hosts_parent AS \"Parent\",\n"
            f"  active_hosts_port AS \"Port\", active_hosts_additional_text AS \"Info\",\n"
            f"  active_hosts_ipv4_last_used AS \"Last seen\"\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('h', 1)}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND active_hosts_name IS NOT NULL\n"
            f"ORDER BY timestamp DESC"),
        "table",
    ),
    (73, "A"): (
        (f"SELECT timestamp AS time, passive_hosts_name AS \"Name\",\n"
            f"  passive_hosts_mac AS \"MAC\", passive_hosts_ipv4 AS \"IPv4\",\n"
            f"  passive_hosts_port AS \"Port\"\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('h', 1)}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND passive_hosts_name IS NOT NULL\n"
            f"ORDER BY timestamp DESC"),
        "table",
    ),
}

# Source refIds whose data the single mapped query of the same panel already returns.
SKIP_REFS = {
    (62, "B"), (62, "C"), (62, "D"), (62, "E"), (62, "F"),
    (20, "A"), (74, "A"), (2, "A"),
    (60, "B"), (60, "C"),
}


def build_system(src):
    d = copy.deepcopy(src)
    patch_inputs(d)
    d["uid"] = "fritzbox-system-questdb"
    d["title"] = "FRITZ!Box Router System (QuestDB)"

    for ann in d["annotations"]["list"]:
        if ann.get("datasource", {}).get("type") == "influxdb":
            ann["enable"] = True
            ann["datasource"] = ds()
            ann["target"] = {
                "format": FORMAT_TABLE,
                "queryType": "sql",
                "rawSql": (
                    f"SELECT timestamp AS time, log_entry AS text, log_type AS tags\n"
                    f"FROM {EVENTS}\n"
                    f"WHERE {TF}\n"
                    f"  AND {BOX_FILTER}\n"
                    f"  AND log_entry IS NOT NULL\n"
                    f"  AND log_type = 'Internet connection'\n"
                    f"ORDER BY timestamp DESC"
                ),
                "selectedFormat": FORMAT_TABLE,
            }

    new_vars = []
    for v in d["templating"]["list"]:
        if v["name"] == "measurement":
            patch_measurement_var(v)
            new_vars.append(v)
        elif v["name"] == "boxtag":
            patch_boxtag_var(v, include_all=False)
            new_vars.append(v)
        elif v["name"] == "timezone":
            patch_timezone_var(v)
            new_vars.append(v)
    d["templating"]["list"] = new_vars
    d["templating"]["list"].append(downsampling_profile_variable())
    d["templating"]["list"].append(downsampling_raw_days_variable())
    d["templating"]["list"].extend(routing_variables("metric_source"))
    d["templating"]["list"].extend(
        routing_variables("metric_source_1d", requested_from=ago("d", 1))
    )
    d["templating"]["list"].extend(
        routing_variables("metric_source_7d", requested_from=ago("d", 7))
    )

    def patch_panels(panels):
        for p in panels:
            if p.get("type") == "row":
                patch_panels(p.get("panels", []))
                continue
            if "datasource" in p:
                p["datasource"] = ds()
            pid = p.get("id")
            new_targets = []
            source_targets = p.get("targets", [])
            if not source_targets and pid in {panel_id for panel_id, _ in SYSTEM_QUERIES}:
                source_targets = [{"refId": "A"}]
            for t in source_targets:
                ref = t.get("refId", "A")
                if (pid, ref) in SKIP_REFS:
                    continue
                key = (pid, ref)
                if key in SYSTEM_QUERIES:
                    sql, fmt = SYSTEM_QUERIES[key]
                    new_targets.append(target(sql, ref, fmt))
                else:
                    raise unmapped_target_error("system dashboard", pid, ref)
            p["targets"] = new_targets
            if pid in {20, 60, 62, 66, 68, 74}:
                p.setdefault("options", {})["showHeader"] = True
                p["transformations"] = []

    patch_panels(d["panels"])
    return d


def build_logs(src):
    d = copy.deepcopy(src)
    patch_inputs(d)
    d["uid"] = "fritzbox-router-logs-questdb"
    d["title"] = "FRITZ!Box Router Logs (QuestDB)"

    for v in d["templating"]["list"]:
        if v["name"] == "measurement":
            patch_measurement_var(v)
        elif v["name"] == "boxtag":
            patch_boxtag_var(v)
        elif v["name"] == "log_type":
            v["datasource"] = ds()
            q = (
                f"SELECT DISTINCT log_type FROM {EVENTS}\n"
                f"WHERE {TF}\n"
                f"  AND {BOX_FILTER}\n"
                f"  AND log_type IS NOT NULL ORDER BY log_type"
            )
            v["definition"] = q
            v["query"] = q

    sql = (
        "SELECT timestamp AS \"Date/Time\", log_type AS \"Log Type\", log_entry AS \"Entry\"\n"
        + f"FROM {EVENTS}\n"
        + f"WHERE {TF}\n"
        + f"  AND {BOX_FILTER}\n"
        + "  AND log_entry IS NOT NULL\n"
        + f"  AND log_type ~ '{LOG_TYPE}'\n"
        + "ORDER BY timestamp DESC"
    )

    for p in d["panels"]:
        if "datasource" in p:
            p["datasource"] = ds()
        p["targets"] = [target_table(sql, "A")]

    return d


def build_calllog(src):
    d = copy.deepcopy(src)
    patch_inputs(d)
    d["uid"] = "fritzbox-call-logs-questdb"
    d["title"] = "FRITZ!Box Call Logs (QuestDB)"

    for v in d["templating"]["list"]:
        if v["name"] == "measurement":
            patch_measurement_var(v)
        elif v["name"] == "boxtag":
            patch_boxtag_var(v)

    sql = (
        "SELECT timestamp AS \"Time\",\n"
        "  last_not_null(call_list_type) AS \"Call Type\",\n"
        "  last_not_null(call_list_caller_number) AS \"Number\",\n"
        "  last_not_null(call_list_caller_name) AS \"Name\",\n"
        "  last_not_null(call_list_duration) AS \"Duration\",\n"
        "  last_not_null(call_list_extension) AS \"Extension\",\n"
        "  last_not_null(call_list_number_called) AS \"Number called\"\n"
        + f"FROM {EVENTS}\n"
        + f"WHERE {TF}\n"
        + f"  AND {BOX_FILTER}\n"
        + "  AND (\n"
        + "    call_list_type IS NOT NULL OR\n"
        + "    call_list_caller_number IS NOT NULL OR\n"
        + "    call_list_caller_name IS NOT NULL OR\n"
        + "    call_list_duration IS NOT NULL OR\n"
        + "    call_list_extension IS NOT NULL OR\n"
        + "    call_list_number_called IS NOT NULL\n"
        + "  )\n"
        + "GROUP BY timestamp, uid\n"
        + "ORDER BY timestamp DESC"
    )

    for p in d["panels"]:
        if "datasource" in p:
            p["datasource"] = ds()
        p["targets"] = [target_table(sql, "A")]
        p["transformations"] = [
            {
                "id": "sortBy",
                "options": {
                    "fields": {},
                    "sort": [{"desc": True, "field": "Time"}],
                },
            },
            {
                "id": "filterByValue",
                "options": {
                    "filters": [
                        {
                            "config": {
                                "id": "equal",
                                "options": {"value": "undefined"},
                            },
                            "fieldName": "Call Type",
                        }
                    ],
                    "match": "any",
                    "type": "exclude",
                },
            },
            {
                "id": "organize",
                "options": {
                    "excludeByName": {},
                    "indexByName": {
                        "Time": 0,
                        "Number": 1,
                        "Name": 2,
                        "Call Type": 3,
                        "Duration": 4,
                        "Extension": 5,
                        "Number called": 6,
                    },
                    "renameByName": {},
                },
            },
        ]

    return d


HA_QUERIES = {
    (2, "A"): (latest_by_name("ha_temperature", "Temperature"), "table"),
    (24, "A"): (
        ts_agg_by_name("ha_temperature", "Temperature", metric_expr=DEVICE_LABEL),
        "time_series",
    ),
    (22, "A"): (
        ts_agg_by_name(
            "ha_heating_tist",
            "Temp ist",
            metric_expr=f"{DEVICE_LABEL} || ' (actual)'",
        ),
        "time_series",
    ),
    (22, "B"): (
        ts_agg_by_name(
            "ha_heating_tsoll",
            "Temp soll",
            metric_expr=f"{DEVICE_LABEL} || ' (set)'",
        ),
        "time_series",
    ),
    (20, "A"): (
        latest_by_name("ha_heating_boostactive", "Boost"),
        "table",
    ),
    (20, "C"): (
        latest_by_name("ha_heating_summeractive", "Summer"),
        "table",
    ),
    (20, "B"): (
        latest_by_name("ha_heating_holidayactive", "Holiday"),
        "table",
    ),
    (20, "I"): (
        latest_by_name("ha_heating_lock", "Locked"),
        "table",
    ),
    (20, "D"): (
        latest_by_name("ha_heating_devicelock", "Device Locked"),
        "table",
    ),
    (20, "E"): (
        latest_by_name("ha_heating_tist", "Temp ist"),
        "table",
    ),
    (20, "F"): (
        latest_by_name("ha_heating_tsoll", "Temp soll"),
        "table",
    ),
    (20, "G"): (
        latest_by_name("ha_heating_komfort", "Temp komfort"),
        "table",
    ),
    (20, "H"): (
        latest_by_name("ha_heating_absenk", "Temp absenk"),
        "table",
    ),
    (8, "A"): (
        latest_by_name("ha_heating_battery", "Battery"),
        "table",
    ),
    (18, "A"): (
        ts_agg_by_name(
            "ha_heating_windowopenactiv",
            "Window State",
            "first",
            value_expr="CASE WHEN ha_heating_windowopenactiv != 0 THEN 1 ELSE 0 END",
            metric_expr=DEVICE_LABEL,
            routed=False,
        ),
        "time_series",
    ),
    (6, "A"): (
        ts_agg_by_name("ha_powermeter_power", "power", metric_expr=f"{DEVICE_LABEL} || ' power'"),
        "time_series",
    ),
    (6, "B"): (
        ts_agg_by_name("ha_powermeter_voltage", "voltage", metric_expr=f"{DEVICE_LABEL} || ' voltage'"),
        "time_series",
    ),
    (6, "C"): (
        ts_counter_last_by_name(
            "ha_powermeter_energy",
            "energy",
            metric_expr=f"{DEVICE_LABEL} || ' energy'",
        ),
        "time_series",
    ),
    (28, "A"): (
        (f"SELECT {DEVICE_DISPLAY} AS \"Name\", ha_device_present AS \"Device Present\",\n"
            f"  ha_devicefunctions AS \"Functions\", ha_fw_version AS \"Firmware Version\",\n"
            f"  ha_hun_fun_interfaces AS \"HAN-FAN Functions\", ha_hun_fun_unittype AS \"HAN-FAN Unit Type\",\n"
            f"  ha_manufacturer AS \"Manufacturer\", ha_product_name AS \"Product Name\"\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('h', 12)}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND id IS NOT NULL\n"
            f"LATEST ON timestamp PARTITION BY box, id\n"
            f"ORDER BY name, id"),
        "table",
    ),
    (34, "A"): (
        (f"SELECT {DEVICE_DISPLAY} AS \"Name\", ha_product_name AS \"Product Name\",\n"
            f"  ha_battery_low AS \"Battery Low\", ha_battery_percent AS \"Battery Level\",\n"
            f"  ha_simpleonoff_state AS \"Device State\", ha_switch_state AS \"Switch State\",\n"
            f"  ha_switch_mode AS \"Switch Mode\", ha_switch_lock AS \"Switch Lock\",\n"
            f"  ha_switch_devicelock AS \"Switch Device Lock\"\n"
            f"FROM {MEASUREMENT}\n"
            f"WHERE timestamp >= {ago('h', 12)}\n"
            f"  AND {BOX_FILTER}\n"
            f"  AND id IS NOT NULL\n"
            f"LATEST ON timestamp PARTITION BY box, id\n"
            f"ORDER BY name, id"),
        "table",
    ),
    (32, "A"): (
        ts_agg_by_name(
            "ha_switch_state",
            "Switch State",
            "first",
            value_expr="CASE WHEN ha_switch_state != 0 THEN 1 ELSE 0 END",
            metric_expr=DEVICE_LABEL,
            routed=False,
        ),
        "time_series",
    ),
    (4, "A"): (
        ts_agg_by_name(
            "ha_simpleonoff_state",
            "Device State",
            "first",
            value_expr="CASE WHEN ha_simpleonoff_state != 0 THEN 1 ELSE 0 END",
            metric_expr=DEVICE_LABEL,
            routed=False,
        ),
        "time_series",
    ),
    (33, "A"): (
        ts_agg_by_name(
            "ha_alert",
            "Alert State",
            "first",
            value_expr="CASE WHEN ha_alert != 0 THEN 1 ELSE 0 END",
            metric_expr=DEVICE_LABEL,
            routed=False,
        ),
        "time_series",
    ),
}


def build_homeauto(src):
    d = copy.deepcopy(src)
    patch_inputs(d)
    d["uid"] = "fritzbox-home-automation-questdb"
    d["title"] = "FRITZ!Box Home Automation (QuestDB)"
    for v in d["templating"]["list"]:
        if v["name"] == "measurement":
            patch_measurement_var(v)
        elif v["name"] == "boxtag":
            patch_boxtag_var(v)
    d["templating"]["list"].append(downsampling_profile_variable())
    d["templating"]["list"].append(downsampling_raw_days_variable())
    d["templating"]["list"].extend(routing_variables("metric_source"))

    def patch_panels(panels):
        filtered = []
        for p in panels:
            if p.get("type") == "row":
                patch_panels(p.get("panels", []))
                filtered.append(p)
                continue
            if "datasource" in p:
                p["datasource"] = ds()
            new_targets = []
            for t in p.get("targets", []):
                ref = t.get("refId", "A")
                key = (p.get("id"), ref)
                if key in HA_QUERIES:
                    sql, fmt = HA_QUERIES[key]
                    new_targets.append(target(sql, ref, fmt))
                else:
                    raise unmapped_target_error("home automation dashboard", p.get("id"), ref)
            p["targets"] = new_targets
            if p.get("id") in {20, 28, 34, 8}:
                p.setdefault("options", {})["showHeader"] = True
                p["transformations"] = []
            filtered.append(p)
        panels[:] = filtered

    patch_panels(d["panels"])
    return d


# (influx2 source, generated QuestDB file, builder); the regression test checks the same set.
DASHBOARDS = (
    ("fritzbox_system_dashboard.json", "01_fritzbox_system_dashboard.json", build_system),
    ("fritzbox_call_log_dashboard.json", "02_fritzbox_call_log_dashboard.json", build_calllog),
    ("fritzbox_logs_dashboard.json", "03_fritzbox_logs_dashboard.json", build_logs),
    ("fritzbox_home_automation_dashboard.json", "04_fritzbox_home_automation_dashboard.json", build_homeauto),
)


if __name__ == "__main__":
    grafana_dir = os.path.join(REPO_ROOT, "utils", "grafana")
    base = os.path.join(grafana_dir, "influx2_dashboards")
    out = os.path.join(grafana_dir, "questdb_dashboards")
    os.makedirs(out, exist_ok=True)

    for fname, dest_fname, builder in DASHBOARDS:
        with open(os.path.join(base, fname), encoding="utf-8") as f:
            src = json.load(f)
        result = builder(src)
        dest = os.path.join(out, dest_fname)
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"Written: {dest}")
