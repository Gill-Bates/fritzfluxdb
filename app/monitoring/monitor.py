#!/usr/bin/env python3
#
# app/monitoring/monitor.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import asyncio
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from gillbates_public_ip import LogSink, PublicIPDetector
from gillbates_speedtest import (
    SpeedtestBusyError,
    SpeedtestCooldownError,
    acquire_speedtest_run_lease_async,
    run_speedtest,
)

from app.monitoring.metrics import MONITORING_EVENT_METRICS
from app.utils.log import get_logger
from app.utils.measurement import FritzMeasurement

log = get_logger()

POLL_INTERVAL = 5.0
# Lets the line settle after a reconnect and merges the reports of both WAN detectors into one run.
SETTLE_DELAY = 30.0
SPEEDTEST_RETRY_DELAY = 900.0


class WanState(Protocol):
    """What the monitors need to know about the WAN line."""

    wan_restored_at: float | None
    wan_address_changed_at: float | None

    @property
    def wan_down(self) -> bool: ...


async def _put_event(queue: asyncio.Queue, box_tag: str, log_type: str, uid: str, values: dict[str, object]) -> None:
    """Queue one row of the events table; `log_entry` makes it visible in the log dashboards."""
    tags = {"log_type": log_type, "uid": uid}
    types = {**MONITORING_EVENT_METRICS, "log_entry": str}
    measurements = [
        FritzMeasurement(name, value, data_type=types[name], box_tag=box_tag, additional_tags=tags, is_event=True)
        for name, value in values.items()
        if value is not None
    ]
    for measurement in measurements:
        # One timestamp for the whole row, so the writer bundles it into one line.
        measurement.timestamp = measurements[0].timestamp
        await queue.put(measurement)


class PublicIPMonitor:
    """Log and store every change of the public address, checked whenever the FRITZ!Box signals one."""

    def __init__(
            self,
            wan: WanState,
            box_tag: str,
            retry_delay: float,
            *,
            detector: PublicIPDetector | None = None,
            clock: Callable[[], float] = time.monotonic):
        self._wan = wan
        self._box_tag = box_tag
        self._retry_delay = retry_delay
        self._found = False
        # A missing IPv6 route is normal and would otherwise be reported on every check.
        self._detector = detector or PublicIPDetector(log=LogSink(debug=log.debug, info=log.debug, warning=log.warning))
        self._clock = clock
        self._checked_at: float | None = None
        self.addresses: dict[str, str] = {}
        self.heartbeat: Callable[[], None] = lambda: None

    def due(self) -> bool:
        if self._wan.wan_down:
            return False
        if self._checked_at is None:
            return True
        signals = (self._wan.wan_restored_at, self._wan.wan_address_changed_at)
        if any(at is not None and at > self._checked_at for at in signals):
            return True
        # Without any answer the last signal is still unconfirmed.
        return not self._found and self._clock() - self._checked_at >= self._retry_delay

    async def check(self, queue: asyncio.Queue) -> None:
        self._checked_at = self._clock()
        result = await self._detector.adetect_all()
        self._found = bool(result.ipv4.address or result.ipv6.address)
        for label, found in (("IPv4", result.ipv4), ("IPv6", result.ipv6)):
            # A failed detection keeps the last known address and is not a change.
            address, previous = found.address, self.addresses.get(found.family)
            if address is None or address == previous:
                continue
            self.addresses[found.family] = address
            if previous is None:
                message = f"Public {label} address is {address}"
            else:
                message = f"Public {label} address changed from {previous} to {address}"
            log.info(message)
            await _put_event(queue, self._box_tag, "public_ip", found.family, {
                "public_ip_address": address,
                "public_ip_previous": previous,
                "log_entry": message,
            })

    async def task_loop(self, queue: asyncio.Queue) -> None:
        while True:
            self.heartbeat()
            if self.due():
                await self.check(queue)
            await asyncio.sleep(POLL_INTERVAL)


class SpeedtestScheduler:
    """Measure the bandwidth at start, after every WAN interruption and at the latest after `max_interval`."""

    def __init__(
            self,
            wan: WanState,
            box_tag: str,
            max_interval: float,
            *,
            state_dir: Path | None = None,
            clock: Callable[[], float] = time.monotonic):
        self._wan = wan
        self._box_tag = box_tag
        self._max_interval = max_interval
        self._state_dir = state_dir or Path(tempfile.gettempdir()) / "fritzfluxdb"
        self._clock = clock
        self._created_at = clock()
        self._success_started_at: float | None = None
        self._attempted_at: float | None = None
        self.heartbeat: Callable[[], None] = lambda: None

    def due(self) -> str | None:
        """Return why a run is due now, or None."""
        now = self._clock()
        restored = self._wan.wan_restored_at
        if self._wan.wan_down or now - (self._created_at if restored is None else restored) < SETTLE_DELAY:
            return None
        if self._success_started_at is None:
            reason = "startup" if restored is None else "wan_restored"
        elif restored is not None and restored > self._success_started_at:
            reason = "wan_restored"
        elif now - self._success_started_at >= self._max_interval:
            reason = "interval"
        else:
            return None
        # A failed attempt waits before the retry, unless the line was restored since.
        if (self._attempted_at is not None and now - self._attempted_at < SPEEDTEST_RETRY_DELAY
                and (restored is None or restored <= self._attempted_at)):
            return None
        return reason

    async def run(self, reason: str, queue: asyncio.Queue) -> None:
        started = self._attempted_at = self._clock()
        try:
            lease = await acquire_speedtest_run_lease_async(self._state_dir)
        except (SpeedtestBusyError, SpeedtestCooldownError) as exc:
            log.debug("Speedtest postponed: %s", exc)
            return
        async with lease:
            log.debug("Starting speedtest (%s)", reason)
            result = await run_speedtest()
            if result["status"] != "ok":
                log.warning("Speedtest failed: %s", result["reason"])
                return
            lease.mark_success()
        self._success_started_at = started
        message = (
            f"Speedtest ({reason}): download {result['download_mbit']} Mbit/s, upload {result['upload_mbit']} Mbit/s, "
            f"ping {result['rtt_ms']} ms, jitter {result['jitter_ms']} ms, server {result['server']}"
        )
        log.info(message)
        await _put_event(queue, self._box_tag, "speedtest", "speedtest", {
            "speedtest_download_mbit": result["download_mbit"],
            "speedtest_upload_mbit": result["upload_mbit"],
            "speedtest_ping_ms": result["rtt_ms"],
            "speedtest_jitter_ms": result["jitter_ms"],
            "speedtest_server": result["server"] or None,
            "speedtest_trigger": reason,
            "log_entry": message,
        })

    async def task_loop(self, queue: asyncio.Queue) -> None:
        while True:
            self.heartbeat()
            reason = self.due()
            if reason is not None:
                await self.run(reason, queue)
            await asyncio.sleep(POLL_INTERVAL)
