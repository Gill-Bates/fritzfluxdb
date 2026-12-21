#!/usr/bin/env python3
#
# tests/test_supervision.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Worker supervision: restart, permanent errors, degraded marker, heartbeats."""
import asyncio
import configparser
import json
import logging
from datetime import UTC, datetime
from unittest.mock import Mock

from gillbates_fritzbox_client.tr064.deadline import MAX_REQUEST_SECONDS
from gillbates_watchdog import AlertKind, ServiceAlert, ServiceState, SupervisionPolicy

from app.fritzbox.config import FritzBoxConfig
from app.fritzbox.handler import FritzBoxHandler
from app.influxdb.handler import DatabaseConfigError, InfluxLogAndConfigWriter
from app.utils import supervision
from app.utils.common import PermanentConfigError
from app.utils.supervision import HEARTBEAT_TIMEOUT, WorkerSupervision

FAST = SupervisionPolicy(
    backoff_initial=0.0, backoff_max=0.0, jitter=0.0, check_interval=0.01, crash_window=60.0, stable_after=0.05
)
LOG = logging.getLogger("test-supervision")


def _ini():
    config = configparser.ConfigParser()
    config.read_dict({"fritzbox": {"hostname": "box", "username": "u", "password": "p"}})
    return config


async def _until(predicate, timeout=5.0):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


def test_a_crashed_worker_is_restarted():
    async def scenario():
        sup = WorkerSupervision(LOG, policy=FAST)
        starts = []

        async def run():
            starts.append(1)
            if len(starts) == 1:
                raise RuntimeError("boom")
            await asyncio.sleep(60)

        sup.add_worker("w", run)
        await _until(lambda: len(starts) == 2)
        sup.begin_shutdown()
        await sup.stop()
        assert not sup.permanent_failure.is_set()

    asyncio.run(scenario())


def test_a_permanent_error_is_not_restarted_and_is_reported():
    for error in (PermanentConfigError("bad config"), DatabaseConfigError("bad db")):
        async def scenario(error=error):
            sup = WorkerSupervision(LOG, policy=FAST)
            starts = []

            async def run():
                starts.append(1)
                raise error

            sup.add_worker("w", run)
            await asyncio.wait_for(sup.permanent_failure.wait(), 5)
            await asyncio.sleep(0.2)  # a restart would show up here
            assert starts == [1]
            assert sup.permanent_error is error
            await sup.stop()

        asyncio.run(scenario())


def test_a_worker_returning_after_the_shutdown_began_is_not_restarted():
    async def scenario():
        sup = WorkerSupervision(LOG, policy=FAST)
        starts = []
        release = asyncio.Event()

        async def run():
            starts.append(1)
            await release.wait()

        sup.add_worker("w", run)
        await _until(lambda: starts)
        sup.begin_shutdown()
        release.set()
        await asyncio.sleep(0.2)
        assert starts == [1]
        await sup.stop()

    asyncio.run(scenario())


def test_a_crash_loop_marks_the_worker_degraded_and_the_marker_follows(tmp_path, monkeypatch):
    marker = tmp_path / "degraded"
    monkeypatch.setattr(supervision, "DEGRADED_FILE", str(marker))
    policy = SupervisionPolicy(
        backoff_initial=0.0, backoff_max=0.0, jitter=0.0, check_interval=0.01, crash_limit=2, degraded_retry=0.05,
        stable_after=0.1,
    )

    async def scenario():
        sup = WorkerSupervision(LOG, policy=policy)
        healthy = asyncio.Event()

        async def run():
            if not healthy.is_set():
                raise RuntimeError("boom")
            await asyncio.sleep(60)

        sup.add_worker("loop", run)
        await _until(marker.exists)
        assert "loop" in json.loads(marker.read_text())
        healthy.set()
        await _until(lambda: not marker.exists())
        sup.begin_shutdown()
        await sup.stop()

    asyncio.run(scenario())


def test_a_worker_without_heartbeat_is_cancelled_and_restarted():
    async def scenario():
        sup = WorkerSupervision(LOG, policy=FAST)
        starts = []

        async def run():
            starts.append(1)
            await asyncio.sleep(60)

        sup.add_worker("hang", run, heartbeat_timeout=0.1)
        await _until(lambda: len(starts) >= 2)
        sup.begin_shutdown()
        await sup.stop()

    asyncio.run(scenario())


def test_the_marker_write_failure_is_logged_and_never_raised(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(supervision, "DEGRADED_FILE", str(tmp_path / "missing-dir" / "degraded"))

    async def scenario():
        sup = WorkerSupervision(LOG, policy=FAST)
        sup.supervisor.is_degraded = lambda: True
        sup.sync_degraded_file()

    with caplog.at_level(logging.WARNING, logger="test-supervision"):
        asyncio.run(scenario())
    assert "Cannot update" in caplog.text


def test_the_heartbeat_timeout_leaves_room_for_many_requests():
    assert HEARTBEAT_TIMEOUT >= 10 * MAX_REQUEST_SECONDS


def test_handlers_default_to_a_callable_noop_heartbeat():
    box = FritzBoxHandler(FritzBoxConfig(_ini()))
    writer = InfluxLogAndConfigWriter(box.config, asyncio.Queue())
    assert box.heartbeat() is None
    assert writer.heartbeat() is None


def test_the_log_writer_loop_beats_every_iteration():
    async def scenario():
        box = FritzBoxHandler(FritzBoxConfig(_ini()))
        writer = InfluxLogAndConfigWriter(box.config, asyncio.Queue())
        writer.heartbeat = Mock()
        task = asyncio.create_task(writer.task_loop(asyncio.Queue()))
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert writer.heartbeat.called

    asyncio.run(scenario())


def test_stop_removes_a_stale_marker(tmp_path, monkeypatch):
    marker = tmp_path / "degraded"
    monkeypatch.setattr(supervision, "DEGRADED_FILE", str(marker))

    async def scenario():
        sup = WorkerSupervision(LOG, policy=FAST)
        marker.write_text("{}")
        await sup.stop()

    asyncio.run(scenario())
    assert not marker.exists()


def _alert(kind):
    return ServiceAlert("w", "worker", kind, datetime.now(UTC), ServiceState.RUNNING)


def test_a_recovery_is_news_only_after_a_crash(caplog):
    async def scenario():
        sup = WorkerSupervision(LOG, policy=FAST)
        sup._on_alert(_alert(AlertKind.RECOVERED))
        sup._on_alert(_alert(AlertKind.CRASHED))
        sup._on_alert(_alert(AlertKind.RECOVERED))
        sup._on_alert(_alert(AlertKind.RECOVERED))
    with caplog.at_level(logging.DEBUG, logger="test-supervision"):
        asyncio.run(scenario())
    recovered = [record.levelno for record in caplog.records if "recovered" in record.getMessage()]
    assert recovered == [logging.DEBUG, logging.INFO, logging.DEBUG]
