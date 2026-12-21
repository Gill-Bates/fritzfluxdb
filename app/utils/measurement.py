#!/usr/bin/env python3
#
# app/utils/measurement.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

from contextlib import suppress
from datetime import UTC, datetime
from types import MappingProxyType

from gillbates_influxdb_client import WritePrecision, to_epoch
from gillbates_questdb_client import (
    escape_questdb_field_key,
    format_questdb_field,
    format_questdb_series,
)

from app.utils.common import parse_bool
from app.utils.log import get_logger

log = get_logger()

# Metric names already reported as unwritable; keeps a persistent NaN from logging every poll.
_unwritable_warned: set[tuple[str, str]] = set()
_UNWRITABLE_WARNED_MAX = 1000


def warn_unwritable(name: str, reason: str) -> None:
    key = (name, reason)
    if key in _unwritable_warned or len(_unwritable_warned) >= _UNWRITABLE_WARNED_MAX:
        return
    _unwritable_warned.add(key)
    log.warning("Dropping value of measurement '%s': %s (reported once)", name, reason)
# Single source for the type suffix of a metric name ("name:int"); unknown names map to nothing.
METRIC_TYPES = MappingProxyType({"str": str, "int": int, "float": float, "bool": bool})


class FritzMeasurement:
    """
        This class holds measurements and renders them as QuestDB line protocol; InfluxDB lines are
        built by the handler with gillbates-influxdb-client.
    """

    default_box_tag_key = "box"
    default_timestamp_precision = WritePrecision.S

    __slots__ = (
        "additional_tags",
        "box_tag",
        "is_event",
        "measurement",
        "name",
        "timestamp",
        "timestamp_precision",
        "value",
    )

    def __init__(self, key, value,
                 data_type=None, box_tag=None,
                 additional_tags=None, timestamp=None,
                 timestamp_precision=None, measurement=None, is_event=False):

        self.name = str(key)
        self.box_tag = str(box_tag) if box_tag is not None else None
        self.value = None

        # Optional override: this point goes to its own measurement instead of the shared one.
        self.measurement = str(measurement) if measurement is not None else None

        # Events (log lines, call list) are idempotent by tags + timestamp and get their own QuestDB table.
        self.is_event = bool(is_event)

        if data_type is not None:
            try:
                # bool("0") / bool("false") would be True, so route bool through the parser
                self.value = parse_bool(value) if data_type is bool else data_type(value)
            except (TypeError, ValueError) as exc:
                if value is not None:
                    log.error(
                        "Unable to convert measurement '%s' using %s: %s",
                        self.name,
                        getattr(data_type, "__name__", data_type),
                        type(exc).__name__,
                    )
        else:
            self.value = self.sanitize_value(value)

        if not isinstance(timestamp, datetime):
            self.timestamp = datetime.now(UTC)
        elif timestamp.tzinfo is None or timestamp.utcoffset() is None:
            log.warning("FritzMeasurement '%s' received naive timestamp; assuming UTC", self.name)
            self.timestamp = timestamp.replace(tzinfo=UTC)
        else:
            self.timestamp = timestamp.astimezone(UTC)

        self.update_timestamp_precision(timestamp_precision)

        self.additional_tags = None

        if isinstance(additional_tags, dict):
            if self.box_tag is not None and self.default_box_tag_key in additional_tags:
                log.warning(
                    "additional_tags must not override reserved tag '%s'; key ignored",
                    self.default_box_tag_key,
                )
                additional_tags = {k: v for k, v in additional_tags.items() if k != self.default_box_tag_key}
            self.additional_tags = dict(additional_tags)

    def __repr__(self):
        return f"{self.timestamp}: {self.name}={self.value} ({self.tags})"

    def update_timestamp_precision(self, precision=None):

        if self.timestamp is None:
            return

        if precision is None:
            precision = self.default_timestamp_precision

        if precision not in (WritePrecision.MS, WritePrecision.US, WritePrecision.S):
            raise ValueError(f"invalid timestamp precision '{precision}'")

        if precision == WritePrecision.MS:
            self.timestamp = self.timestamp.replace(
                microsecond=(self.timestamp.microsecond // 1_000) * 1_000
            )
        elif precision == WritePrecision.S:
            self.timestamp = self.timestamp.replace(microsecond=0)

        self.timestamp_precision = precision

    def sanitize_value(self, value):

        if value is None:
            return None

        if isinstance(value, (int, bool, float)):
            return value

        if not isinstance(value, str):
            log.error(f"Returned value for '{self.name}' has incompatible type '{type(value)}', "
                      f"returning '0'")
            return 0

        value = value.strip()

        if "." in value:
            with suppress(ValueError):
                return float(value)

        with suppress(ValueError):
            return int(value)

        return value

    @property
    def tags(self):

        tags = {}
        if self.box_tag is not None:
            tags[self.default_box_tag_key] = self.box_tag

        if self.additional_tags is not None:
            tags = {**tags, **self.additional_tags}

        return tags

    def line_protocol_series(self, measurement_name: str, exclude_tags: frozenset[str] = frozenset()) -> str:
        """Return the QuestDB series identifier for this measurement."""
        tags = {key: value for key, value in self.tags.items() if key not in exclude_tags}
        effective_measurement = self.measurement if self.measurement is not None else measurement_name
        return format_questdb_series(effective_measurement, tags)

    def line_protocol_field(self, field_name: str | None = None) -> str:
        """
            returns the escaped 'key=value' field of this point, or an empty string if the value can't be written
        """

        if self.value is None:
            return ""

        try:
            fk = escape_questdb_field_key(self.name if field_name is None else field_name)
            fv = format_questdb_field(self.value)
        except (ValueError, TypeError) as error:
            reason = "non-finite float" if isinstance(self.value, float) else str(error)
            warn_unwritable(self.name, reason)
            return ""
        return f"{fk}={fv}"

    def line_protocol_timestamp(self) -> int:

        return to_epoch(self.timestamp, WritePrecision(self.timestamp_precision))
