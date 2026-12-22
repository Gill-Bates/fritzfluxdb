#!/usr/bin/env python3
#
# app/monitoring/config.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

from typing import ClassVar

from pydantic import ConfigDict, Field

from app.utils.settings import ConfigModel


class PublicIPConfig(ConfigModel):
    """Public address monitoring options, read from the environment and the INI section."""

    model_config = ConfigDict(frozen=True)

    config_section_name: ClassVar[str] = "public_ip"
    label: ClassVar[str] = "PublicIP"

    enabled: bool = True
    interval: int = Field(default=300, ge=60, le=86400)


class SpeedtestConfig(ConfigModel):
    """Speedtest options, read from the environment and the INI section."""

    model_config = ConfigDict(frozen=True)

    config_section_name: ClassVar[str] = "speedtest"
    label: ClassVar[str] = "Speedtest"

    enabled: bool = True
    max_interval_hours: int = Field(default=24, ge=1, le=24)
