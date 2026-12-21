#!/usr/bin/env python3
#
# tests/test_request_deadline.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""The overall per-request deadline of the TR-064 client and the Lua handler (CR-01 / B9)."""

import time

import httpx2
import pytest

from app.fritzbox.handler import FritzBoxLuaHandler

SECRET = "s3cret-pass"


class _Trickle(httpx2.SyncByteStream):
    """Endless body: one byte per pause, so no per-read httpx2 timeout ever fires."""

    def __init__(self, pause: float = 0.02) -> None:
        self.pause = pause

    def __iter__(self):
        while True:
            time.sleep(self.pause)
            yield b"x"


def _trickling_transport() -> httpx2.MockTransport:
    return httpx2.MockTransport(lambda request: httpx2.Response(200, stream=_Trickle()))


def test_lua_fetch_stops_a_trickling_response_with_an_httpx2_timeout():
    session = httpx2.Client(transport=_trickling_transport(), timeout=httpx2.Timeout(0.3))
    started = time.monotonic()
    try:
        with pytest.raises(httpx2.ReadTimeout) as caught:
            FritzBoxLuaHandler._fetch(session, "GET", "http://box/login_sid.lua", 1_000_000, params={"sid": SECRET})
    finally:
        session.close()
    assert time.monotonic() - started < 3
    assert SECRET not in str(caught.value)
