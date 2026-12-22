#!/usr/bin/env python3
#
# app/utils/supervision.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import asyncio
import json
import logging
import os
import tempfile
from collections.abc import Awaitable, Callable

from gillbates_watchdog import (
    AlertKind,
    AlertReason,
    ServiceAlert,
    ServiceSpec,
    ServiceSupervisor,
    SupervisionPolicy,
)

from app.utils.common import PermanentConfigError

# Longest silence is one thread call (<= 10 s per request); 300 s leaves 30 requests of slack.
HEARTBEAT_TIMEOUT = 300.0
# Healthcheck marker, see the Compose files; /tmp is the container's tmpfs.
DEGRADED_FILE = "/tmp/fritzfluxdb.degraded"
# In-flight requests need at most SHUTDOWN_DRAIN_TIMEOUT (5 s) after the cancel, plus a margin.
STOP_CANCEL_TIMEOUT = 10.0


def no_heartbeat() -> None:
    """Default liveness callback of a handler that runs without supervision."""


class WorkerSupervision:
    """Restart crashed or hung workers; a PermanentConfigError ends the run instead of a restart."""

    def __init__(self, log: logging.Logger, *, policy: SupervisionPolicy | None = None) -> None:
        self._log = log
        self._policy = policy or SupervisionPolicy()
        self.supervisor = ServiceSupervisor(self._policy, notifier=self._on_alert)
        self.permanent_failure = asyncio.Event()
        self.permanent_error: PermanentConfigError | None = None
        self._open_incidents: set[str] = set()
        self._clear_degraded_file()

    def add_worker(
        self,
        name: str,
        run: Callable[[], Awaitable[None]],
        *,
        heartbeat_timeout: float = HEARTBEAT_TIMEOUT,
    ) -> Callable[[], None]:
        """Supervise `run` under `name` and return the heartbeat callback of that worker."""

        async def wrapped() -> None:
            try:
                await run()
            except PermanentConfigError as exc:
                self.permanent_error = self.permanent_error or exc
                # Before the return, so the supervisor sees a shutdown and not a crash.
                self.supervisor.begin_shutdown()
                self.permanent_failure.set()

        self.supervisor.add(ServiceSpec(name, wrapped, heartbeat_timeout=heartbeat_timeout))
        return lambda: self.supervisor.heartbeat(name)

    def begin_shutdown(self) -> None:
        self.supervisor.begin_shutdown()

    async def stop(self) -> None:
        """Cancel all workers at once (they have no stop hook) and remove the degraded marker."""
        try:
            await self.supervisor.stop(timeout=0.0, cancel_timeout=STOP_CANCEL_TIMEOUT)
        finally:
            self._clear_degraded_file()

    def sync_degraded_file(self) -> None:
        """Write the marker while any worker is degraded, remove it otherwise; never raises."""
        try:
            if not self.supervisor.is_degraded():
                self._clear_degraded_file()
                return
            degraded = {
                name: status.as_dict()
                for name, status in self.supervisor.snapshot().items()
                if status.state.value == "degraded"
            }
            directory = os.path.dirname(DEGRADED_FILE) or "."
            fd, tmp_path = tempfile.mkstemp(prefix=".fritzfluxdb.degraded.", dir=directory)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(degraded, handle)
                os.replace(tmp_path, DEGRADED_FILE)
            except BaseException:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise
        except OSError as exc:
            self._log.warning("Cannot update %s: %s", DEGRADED_FILE, exc)

    def _clear_degraded_file(self) -> None:
        try:
            os.unlink(DEGRADED_FILE)
        except FileNotFoundError:
            pass
        except OSError as exc:
            self._log.warning("Cannot remove %s: %s", DEGRADED_FILE, exc)

    def _on_alert(self, alert: ServiceAlert) -> None:
        if alert.kind is not AlertKind.RECOVERED:
            self._open_incidents.add(alert.service)
        if alert.kind is AlertKind.CRASHED:
            self._log.warning("Background task '%s' crashed (%s); restarting", alert.label, alert.exc_type)
        elif alert.kind is AlertKind.DEGRADED:
            reason = alert.reason.value if alert.reason else "unknown"
            if alert.reason is AlertReason.HANG_NOT_CANCELLABLE:
                outlook = "the restart is held until the stuck task ends"
            else:
                outlook = f"restarts continue every {self._policy.degraded_retry:.0f} s"
            self._log.error("Background task '%s' is degraded (%s): %s", alert.label, reason, outlook)
        elif alert.kind is AlertKind.RECOVERED:
            # The watchdog also reports the first stable run after start; only a real incident is news.
            level = logging.INFO if alert.service in self._open_incidents else logging.DEBUG
            self._open_incidents.discard(alert.service)
            self._log.log(level, "Background task '%s' recovered", alert.label)
        self.sync_degraded_file()
