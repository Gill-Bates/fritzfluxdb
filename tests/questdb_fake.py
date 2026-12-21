#!/usr/bin/env python3
#
# tests/questdb_fake.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Database endpoints behind httpx2 mock transports, so tests exercise the real package clients."""

import inspect
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import httpx2
from gillbates_influxdb_client import (
    NO_RETRY,
    AsyncInfluxDBClient,
    InfluxDBConfig,
    InfluxDBVersion,
)
from gillbates_questdb_client import AsyncQuestDBClient, QuestDBConfig


def fake_questdb(respond: Callable, *, config: QuestDBConfig | None = None) -> AsyncQuestDBClient:
    """Client whose /exec answers come from `respond(query)`.

    `respond` returns the JSON body (a dict), a plain string (a non-JSON 200 answer) or an exception: an `httpx2.HTTPStatusError` becomes
    that HTTP status, a `RuntimeError` a 400 with the message as SQL error, any other `httpx2.HTTPError`
    is raised from the transport (connection lost).
    """

    async def handler(request: httpx2.Request) -> httpx2.Response:
        query = parse_qs(urlsplit(str(request.url)).query)["query"][0]
        answer = respond(query)
        if inspect.isawaitable(answer):
            answer = await answer
        if isinstance(answer, str):
            return httpx2.Response(200, text=answer, request=request)
        if isinstance(answer, httpx2.HTTPStatusError):
            return httpx2.Response(answer.response.status_code, request=request)
        if isinstance(answer, RuntimeError):
            return httpx2.Response(400, json={"error": str(answer), "position": 0}, request=request)
        if isinstance(answer, BaseException):
            raise answer
        return httpx2.Response(200, json=answer, request=request)

    return AsyncQuestDBClient(config or QuestDBConfig(), transport=httpx2.MockTransport(handler))


def status_error(code: int) -> httpx2.HTTPStatusError:
    """An answer for `fake_questdb` that makes /exec reply with HTTP `code`."""
    request = httpx2.Request("GET", "http://questdb:9000/exec")
    return httpx2.HTTPStatusError(str(code), request=request, response=httpx2.Response(code, request=request))


def fake_write_client(version: int | str, respond: Callable[[httpx2.Request], httpx2.Response | BaseException]):
    """The write client the handler builds for `version` (1, 2 or "questdb"), answered by `respond(request)`.

    `respond` returns the HTTP answer, or an exception that the transport raises (connection lost).
    """

    def transport(request: httpx2.Request) -> httpx2.Response:
        answer = respond(request)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    if version == "questdb":
        return AsyncQuestDBClient(QuestDBConfig(), transport=httpx2.MockTransport(transport))
    mock = httpx2.MockTransport(transport)
    config = InfluxDBConfig(
        version=InfluxDBVersion.V1 if version == 1 else InfluxDBVersion.V2,
        database="d", token="t", organization="o", bucket="b",
    )
    return AsyncInfluxDBClient(config, retry=NO_RETRY, transport=mock)
