#!/usr/bin/env python3
#
# tests/test_fritzbox_service_backoff.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import pytest

from app.fritzbox.service_handler import FritzBoxService


def make_service(interval=10):
    return FritzBoxService({
        "name": "TestService",
        "interval": interval,
        "value_instances": {},
    })


def test_failed_query_backs_off_until_next_retry():
    service = make_service()

    assert service.should_be_requested() is True

    assert service.set_failed_query_now() == 10.0
    assert service.failure_count == 1
    assert service.should_be_requested() is False

    service._next_request_monotonic = 0.0
    assert service.should_be_requested() is True

    assert service.set_failed_query_now() == 20.0
    assert service.failure_count == 2
    assert service.should_be_requested() is False


def test_successful_query_resets_backoff_and_uses_service_interval():
    service = make_service(interval=30)

    assert service.set_failed_query_now() == 30.0
    assert service.failure_count == 1

    service.set_last_query_now()

    assert service.failure_count == 0
    assert service.should_be_requested() is False

    service._next_request_monotonic = 0.0
    assert service.should_be_requested() is True


def test_failed_query_backoff_stays_capped_after_many_failures():
    service = make_service()
    service.failure_count = 2_000

    assert service.set_failed_query_now() == 300.0
    assert service.failure_count == 2_001


@pytest.mark.parametrize("params", [[], "", 1])
def test_service_rejects_falsy_non_mapping_params(params):
    with pytest.raises(TypeError, match="params must be a dict"):
        FritzBoxService({"name": "TestService", "params": params, "value_instances": {}})


@pytest.mark.parametrize("params", [None, {}])
def test_service_accepts_none_or_mapping_params(params):
    service = FritzBoxService({"name": "TestService", "params": params, "value_instances": {}})

    assert service.params == ({} if params is None else params)


@pytest.mark.parametrize("interval", [float("nan"), float("inf"), float("-inf"), 0, -1, True, False])
def test_non_finite_or_non_positive_service_interval_is_rejected(interval):
    from app.fritzbox.service_handler import FritzBoxTR064Service
    with pytest.raises(ValueError, match="invalid interval"):
        FritzBoxTR064Service({"name": "x", "actions": ["GetInfo"], "interval": interval, "value_instances": {}})
