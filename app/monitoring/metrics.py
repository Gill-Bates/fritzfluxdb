#!/usr/bin/env python3
#
# app/monitoring/metrics.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Event columns written by the monitor; the QuestDB events table is derived from them."""

from types import MappingProxyType

MONITORING_EVENT_METRICS = MappingProxyType({
    "public_ip_address": str,
    "public_ip_previous": str,
    "speedtest_download_mbit": float,
    "speedtest_upload_mbit": float,
    "speedtest_ping_ms": float,
    "speedtest_jitter_ms": float,
    "speedtest_server": str,
    "speedtest_trigger": str,
})
