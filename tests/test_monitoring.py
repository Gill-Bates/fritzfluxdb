#!/usr/bin/env python3
#
# tests/test_monitoring.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Public address and speedtest monitoring: triggers, stored rows and the events schema."""

import asyncio
import configparser
import logging
from types import SimpleNamespace

from gillbates_public_ip import FamilyResult, PublicIPs

from app.fritzbox.config import FritzBoxConfig
from app.fritzbox.handler import FritzBoxHandler
from app.influxdb.handler import questdb_event_columns
from app.monitoring import monitor as monitoring
from app.monitoring.metrics import MONITORING_EVENT_METRICS
from app.utils import log as app_log


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def _wan():
    return SimpleNamespace(wan_down=False, wan_restored_at=None, wan_address_changed_at=None)


def _drain(queue):
    return {m.name: m for m in [queue.get_nowait() for _ in range(queue.qsize())]}


def test_speedtest_runs_at_start_after_interruption_and_at_latest_after_the_interval(tmp_path, monkeypatch, caplog):
    async def fake_run():
        return {"status": "ok", "download_mbit": 100.0, "upload_mbit": 40.0, "rtt_ms": 9.0, "jitter_ms": 1.0,
                "server": "test"}

    monkeypatch.setattr(monitoring, "run_speedtest", fake_run)
    clock, wan, queue = Clock(), _wan(), asyncio.Queue()
    scheduler = monitoring.SpeedtestScheduler(wan, "box", 86400, state_dir=tmp_path, clock=clock)

    assert scheduler.due() is None
    clock.now += 60
    assert scheduler.due() == "startup"
    with caplog.at_level(logging.DEBUG, logger="fritzFlux"):
        asyncio.run(scheduler.run("startup", queue))
    assert [(record.levelno, record.getMessage()) for record in caplog.records if "speedtest" in record.getMessage().lower()] == [
        (logging.DEBUG, "Starting speedtest (startup)"),
        (logging.INFO, "Speedtest (startup): download 100.0 Mbit/s, upload 40.0 Mbit/s, ping 9.0 ms, jitter 1.0 ms, server test"),
    ]
    rows = _drain(queue)
    assert rows["speedtest_download_mbit"].value == 100.0
    assert len({m.timestamp for m in rows.values()}) == 1
    assert set(rows) <= set(questdb_event_columns())

    clock.now += 3600
    assert scheduler.due() is None
    wan.wan_down = True
    clock.now += 86400
    assert scheduler.due() is None
    wan.wan_down = False
    assert scheduler.due() == "interval"
    wan.wan_restored_at = clock.now
    assert scheduler.due() is None
    clock.now += monitoring.SETTLE_DELAY
    assert scheduler.due() == "wan_restored"


def test_speedtest_command_is_visible_only_at_debug(monkeypatch, caplog):
    monkeypatch.setattr(app_log.LINE_LOG, "setup", lambda level: None)
    project_logger = app_log.get_logger()
    speedtest_logger = logging.getLogger("gillbates_speedtest.tester")
    original_level = project_logger.level
    try:
        for level in ("INFO", "DEBUG"):
            app_log.setup_logging(level)
            with caplog.at_level(logging.DEBUG, logger="gillbates_speedtest.tester"):
                speedtest_logger.info("SPEEDTEST cmd=%s", "librespeed-cli")
                speedtest_logger.warning("Speedtest warning")
            records = [(record.levelno, record.getMessage()) for record in caplog.records]
            assert (logging.DEBUG, "SPEEDTEST cmd=librespeed-cli") in records if level == "DEBUG" else not any(
                "SPEEDTEST cmd=" in message for _, message in records
            )
            assert (logging.WARNING, "Speedtest warning") in records
            caplog.clear()
    finally:
        project_logger.setLevel(original_level)
        speedtest_logger.removeFilter(app_log._speedtest_log_filter)


def test_failed_speedtest_waits_before_the_retry_unless_the_line_was_restored(tmp_path, monkeypatch):
    async def fake_run():
        return {"status": "error", "reason": "offline"}

    monkeypatch.setattr(monitoring, "run_speedtest", fake_run)
    clock, wan, queue = Clock(), _wan(), asyncio.Queue()
    scheduler = monitoring.SpeedtestScheduler(wan, "box", 86400, state_dir=tmp_path, clock=clock)
    clock.now += 60
    asyncio.run(scheduler.run("startup", queue))

    assert queue.empty()
    assert scheduler.due() is None
    wan.wan_restored_at = clock.now + 1
    clock.now += 1 + monitoring.SETTLE_DELAY
    assert scheduler.due() == "wan_restored"


def test_public_ip_change_is_logged_and_stored_once(caplog):
    addresses = iter(["198.51.100.1", "198.51.100.1", None, "198.51.100.2"])

    class Detector:
        async def adetect_all(self):
            return PublicIPs(FamilyResult("ipv4", next(addresses)), FamilyResult("ipv6"), in_container=True)

    queue = asyncio.Queue()
    watcher = monitoring.PublicIPMonitor(_wan(), "box", 10, detector=Detector())
    stored = []
    with caplog.at_level("INFO", logger="fritzFlux"):
        for _ in range(4):
            asyncio.run(watcher.check(queue))
            stored.append(_drain(queue))

    assert [bool(rows) for rows in stored] == [True, False, False, True]
    assert stored[3]["public_ip_previous"].value == "198.51.100.1"
    assert "changed from 198.51.100.1 to 198.51.100.2" in caplog.text


def test_public_ip_is_checked_at_start_and_on_fritzbox_signals_only():
    class Detector:
        address = "198.51.100.1"

        async def adetect_all(self):
            return PublicIPs(FamilyResult("ipv4", self.address), FamilyResult("ipv6"), in_container=True)

    clock, wan, detector = Clock(), _wan(), Detector()
    watcher = monitoring.PublicIPMonitor(wan, "box", 10, detector=detector, clock=clock)
    assert watcher.due()
    asyncio.run(watcher.check(asyncio.Queue()))
    clock.now += 7 * 86400
    assert not watcher.due()

    wan.wan_address_changed_at = clock.now
    clock.now += 1
    assert watcher.due()
    detector.address = None
    asyncio.run(watcher.check(asyncio.Queue()))
    assert not watcher.due()
    clock.now += 10
    assert watcher.due()


def test_fritzbox_reports_a_changed_external_address_but_not_the_first_one():
    handler = FritzBoxHandler(FritzBoxConfig(configparser.ConfigParser()))
    handler._observe_wan_address({"NewExternalIPAddress": "198.51.100.1"})
    handler._observe_wan_address({"NewExternalIPAddress": "0.0.0.0"})
    assert handler.wan_address_changed_at is None
    handler._observe_wan_address({"NewExternalIPAddress": "198.51.100.2"})
    assert handler.wan_address_changed_at is not None


def test_events_table_has_every_monitoring_column():
    assert set(MONITORING_EVENT_METRICS) <= set(questdb_event_columns())
