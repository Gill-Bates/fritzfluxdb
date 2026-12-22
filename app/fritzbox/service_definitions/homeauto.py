#!/usr/bin/env python3
#
# app/fritzbox/service_definitions/homeauto.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""
    FritzBox home automation interface description (German):
    https://fritz.support/resources/AHA-HTTP-Interface.pdf
"""

import random
from datetime import UTC, datetime
from importlib.resources import files

import xmltodict
from gillbates_fritzbox_client.tr064.exceptions import TR064ProtocolError
from gillbates_fritzbox_client.tr064.xmlsafe import parse_xml

from app.fritzbox.service_definitions import lua_services
from app.fritzbox.service_definitions.helpers import response_path, warn_rate_limited
from app.fritzbox.service_handler import FritzBoxLuaURLPath
from app.utils.common import grab, in_test_mode

home_automation_device_classes = {
    0:  "HAN-FUN",
    1:  "UNDEFINED 1",
    2:  "Light",
    3:  "UNDEFINED 3",
    4:  "Alarm Sensor",
    5:  "AVM Button",
    6:  "Heating Regulator",
    7:  "Energy Measurement",
    8:  "Temperature Sensor",
    9:  "Switchable Power Sockets",
    10: "AVM DECT Repeater",
    11: "Microphone",
    12: "UNDEFINED 12",
    13: "HAN-FUN-Unit",
    14: "UNDEFINED 14",
    15: "Switchable Device",
    16: "Dimmable Device",
    17: "Light with Adjustable Color",
    18: "Blinds"
}

hun_fun_unit_types = {
    "273": "SIMPLE_BUTTON",
    "256": "SIMPLE_ON_OFF_SWITCHABLE",
    "257": "SIMPLE_ON_OFF_SWITCH",
    "262": "AC_OUTLET",
    "263": "AC_OUTLET_SIMPLE_POWER_METERING",
    "264": "SIMPLE_LIGHT",
    "265": "DIMMABLE_LIGHT",
    "266": "DIMMER_SWITCH",
    "277": "COLOR_BULB",
    "278": "DIMMABLE_COLOR_BULB",
    "281": "BLIND",
    "282": "LAMELLAR",
    "512": "SIMPLE_DETECTOR",
    "513": "DOOR_OPEN_CLOSE_DETECTOR",
    "514": "WINDOW_OPEN_CLOSE_DETECTOR",
    "515": "MOTION_DETECTOR",
    "518": "FLOOD_DETECTOR",
    "519": "GLAS_BREAK_DETECTOR",
    "520": "VIBRATION_DETECTOR",
    "640": "SIREN"
}

hun_fun_interface_types = {
    "277": "KEEP_ALIVE",
    "256": "ALERT",
    "512": "ON_OFF",
    "513": "LEVEL_CTRL",
    "514": "COLOR_CTRL",
    "516": "OPEN_CLOSE",
    "517": "OPEN_CLOSE_CONFIG",
    "772": "SIMPLE_BUTTON",
    "1024": "SUOTA-Update"
}

test_data = None
TEST_FILE_LOCATION = files(__package__).joinpath("homeauto_sample.xml")
test_start_ts = datetime.now(UTC).timestamp()


def _device_tags(data) -> dict[str, str]:
    """Tag a device by its AVM identifier (AIN) as stable `id`; the name is display-only."""
    if not isinstance(data, dict):
        return {}
    tags = {}
    identifier = data.get("@identifier")
    if identifier is not None and str(identifier).strip():
        tags["id"] = str(identifier).strip()
    name = data.get("name")
    if name:
        tags["name"] = str(name)
    return tags


def force_int(data, path: str, default: int = 0) -> int:
    """
    cast 'path' in data (object) to integer,
    if this fails return default (a malformed value is logged rate-limited)
    """

    value = grab(data, path)
    # absent and blank fields (e.g. an empty colorcontrol temperature) are normal
    if value is None or (isinstance(value, str) and not value.strip()):
        return default

    try:
        return int(value)
    except (TypeError, ValueError):
        warn_rate_limited(
            ("homeauto", "force_int", path, type(value).__name__),
            "Home automation value at '%s' is not an integer (%s), using %d",
            path, type(value).__name__, default,
        )
        return default


def has_integer_value(data, path: str) -> bool:
    """Exclude absent or malformed numeric fields while retaining an actual zero."""
    value = grab(data, path)
    if value is None:
        return False
    try:
        int(value)
    except (TypeError, ValueError):
        return False
    return True


def missing_hkr_value(data, path: str) -> bool:
    return not isinstance(data, dict) or "hkr" not in data or not has_integer_value(data, path)


def avm_temp_map(
    value: int | str, input_min: int, input_max: int, output_min: int, output_max: int
) -> float:
    """
    Map home temperature data for AVM devices back to °C;
    the AVM special values 253 and 254 are passed through unchanged
    """

    int_value = int(value)

    if int_value in [253, 254]:
        return float(int_value)
    if int_value < input_min:
        return float(output_min)
    if int_value > input_max:
        return float(output_max)

    return (int_value-input_min)/(input_max-input_min)*(output_max-output_min)+output_min


def get_ha_temperature(data) -> float:

    if in_test_mode():
        return random.randrange(220, 250) / 10

    return (int(grab(data, "temperature.celsius")) + int(grab(data, "temperature.offset")))/10


def get_ha_powermeter_power(data) -> float:

    if in_test_mode():
        return random.randrange(300_000, 500_000) / 1000

    return int(grab(data, "powermeter.power")) / 1000


def get_ha_powermeter_energy(data) -> float:

    energy = float(grab(data, "powermeter.energy", fallback="0"))
    if in_test_mode():
        return energy + float(datetime.now(UTC).timestamp() - test_start_ts)

    return energy


def get_ha_powermeter_voltage(data) -> float:

    if in_test_mode():
        return random.randrange(225_000, 234_000) / 1000

    return int(grab(data, "powermeter.voltage")) / 1000


def get_ha_switch_state(data) -> int:

    if in_test_mode():
        return int((datetime.now(UTC).timestamp() - test_start_ts) / 1000) % 2

    return force_int(data, "switch.state")


def get_ha_alert_state(data) -> int:

    if in_test_mode():
        return int((datetime.now(UTC).timestamp() - test_start_ts) / 600) % 2

    return force_int(data, "alert.state")


def decode_function_bitmask(bitmask: int | str | None) -> list[str]:

    return_values = []
    try:
        binary_value = int(bitmask)
    except (TypeError, ValueError):
        return return_values

    for bit_shift, value in home_automation_device_classes.items():

        if binary_value & 1 << bit_shift:
            return_values.append(value)

    return return_values


def reformat_homeauto_device_list(data):

    device_list = data.get("devicelist")

    if not isinstance(device_list, dict):
        data["devicelist"] = {"device": []}
        return data

    devices = device_list.get("device", [])
    if not isinstance(devices, list):
        devices = [devices] if isinstance(devices, dict) else []

    devices_by_id = {x.get("@id"): x for x in devices if isinstance(x, dict)}

    hun_fun_device_id = 0  # these need to be skipped and only scraped for the @fwversion
    hun_fun_unit_id = 13   # these ones are kept

    new_device_list = []
    for device in devices:
        if not isinstance(device, dict):
            continue

        device_functions = decode_function_bitmask(device.get("@functionbitmask"))

        # the device-class names feed the ha_devicefunctions metric
        device["@devicefunctions"] = device_functions

        if home_automation_device_classes[hun_fun_device_id] in device_functions:
            continue

        if home_automation_device_classes[hun_fun_unit_id] in device_functions:

            parent_unit_id = grab(device, "etsiunitinfo.etsideviceid")
            if parent_unit_id is None:
                continue

            device["etsiunitinfo"]["unittype"] = hun_fun_unit_types.get(grab(device, "etsiunitinfo.unittype"), "")
            device["etsiunitinfo"]["interfaces"] = hun_fun_interface_types.get(grab(device, "etsiunitinfo.interfaces"), "")

            hun_fun_device_fw = devices_by_id.get(parent_unit_id, {}).get("@fwversion")
            if hun_fun_device_fw is not None:
                device["@fwversion"] = hun_fun_device_fw

        new_device_list.append(device)

    data["devicelist"]["device"] = new_device_list
    return data


def prepare_response_data(response):
    """
    handler to prepare returned data for parsing

    Parameters
    ----------
    response: httpx2.Response
        the FritzBox request response

    Return
    ------
    dict: xml response parsed to dict
    """

    global test_data

    if in_test_mode():
        if test_data is None:
            try:
                test_data = TEST_FILE_LOCATION.read_text(encoding="utf-8")
            except OSError as exc:
                raise ValueError(
                    f"TESTMODE is enabled but the sample file '{TEST_FILE_LOCATION}' is unavailable: {exc}"
                ) from exc

        content = test_data.encode()
    else:
        if response.status_code != 200:
            raise ValueError(f"unexpected HTTP status {response.status_code} for {response_path(response)}")

        content = response.content

    MAX_RESPONSE_BYTES = 2_000_000
    # The package enforces size, DTD, depth and element limits; xmltodict only builds the mapping.
    try:
        parse_xml(content, max_bytes=MAX_RESPONSE_BYTES)
    except TR064ProtocolError as exc:
        raise ValueError(f"invalid home automation XML response: {exc}") from exc

    try:
        parsed = xmltodict.parse(content, force_list=("device",), disable_entities=True)
    except Exception as exc:
        raise ValueError(f"invalid home automation XML response: {exc}") from exc

    return reformat_homeauto_device_list(parsed)


lua_services.append(
    {
        "name": "Home Automation",
        "os_min_versions": "7.29",
        "url_path": FritzBoxLuaURLPath.homeautomation,
        "method": "GET",
        "params": {
            "switchcmd": "getdevicelistinfos"
        },
        "response_parser": prepare_response_data,
        "interval": 60,
        "value_instances": {
            # Base Data
            "ha_fw_version": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": str,
                    "tags_function": _device_tags,
                    "data_path": "@fwversion"
                }
            },
            "ha_product_name": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": str,
                    "tags_function": _device_tags,
                    "data_path": "@productname"
                }
            },
            "ha_manufacturer": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": str,
                    "tags_function": _device_tags,
                    "data_path": "@manufacturer"
                }
            },
            "ha_devicefunctions": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": str,
                    "tags_function": _device_tags,
                    "value_function": lambda data: ", ".join(data.get("@devicefunctions"))
                }
            },

            "ha_device_present": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "data_path": "present"
                }
            },

            # Battery data
            "ha_battery_percent": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "data_path": "battery",
                    "exclude_filter_function": lambda data: "battery" not in data
                }
            },
            "ha_battery_low": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "data_path": "batterylow",
                    "exclude_filter_function": lambda data: "batterylow" not in data
                }
            },

            # Temperature
            "ha_temperature": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": get_ha_temperature,
                    "exclude_filter_function": lambda data: (
                        grab(data, "temperature.celsius") is None or grab(data, "temperature.offset") is None
                    )
                }
            },
            "ha_temperature_celsius": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": lambda data: (
                        int(grab(data, "temperature.celsius")) / 10
                    ),
                    "exclude_filter_function": lambda data: grab(data, "temperature.celsius") is None
                }
            },
            "ha_temperature_offset": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": lambda data: (
                        int(grab(data, "temperature.offset")) / 10
                    ),
                    "exclude_filter_function": lambda data: grab(data, "temperature.offset") is None
                }
            },

            # Power
            "ha_powermeter_power": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": get_ha_powermeter_power,
                    "exclude_filter_function": lambda data: grab(data, "powermeter.power") is None
                }
            },
            "ha_powermeter_energy": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": get_ha_powermeter_energy,
                    "exclude_filter_function": lambda data: grab(data, "powermeter.energy") is None
                }
            },
            "ha_powermeter_voltage": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": get_ha_powermeter_voltage,
                    "exclude_filter_function": lambda data: grab(data, "powermeter.voltage") is None
                }
            },

            # Switch data
            "ha_switch_state": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": get_ha_switch_state,
                    "exclude_filter_function": lambda data: "switch" not in data
                }
            },
            "ha_switch_mode": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": str,
                    "tags_function": _device_tags,
                    "value_function": lambda data: grab(data, "switch.mode", fallback=""),
                    "exclude_filter_function": lambda data: "switch" not in data
                }
            },
            "ha_switch_lock": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "switch.lock"),
                    "exclude_filter_function": lambda data: "switch" not in data
                }
            },
            "ha_switch_devicelock": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "switch.devicelock"),
                    "exclude_filter_function": lambda data: "switch" not in data
                }
            },
            "ha_simpleonoff_state": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "simpleonoff.state"),
                    "exclude_filter_function": lambda data: "simpleonoff" not in data
                }
            },
            "ha_levelcontrol_level": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "levelcontrol.levelpercentage"),
                    "exclude_filter_function": lambda data: "levelcontrol" not in data
                }
            },

            # HUN-FUN device data
            "ha_hun_fun_interfaces": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": str,
                    "tags_function": _device_tags,
                    "value_function": lambda data: grab(data, "etsiunitinfo.interfaces"),
                    "exclude_filter_function": lambda data: "etsiunitinfo" not in data
                }
            },
            "ha_hun_fun_unittype": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": str,
                    "tags_function": _device_tags,
                    "value_function": lambda data: grab(data, "etsiunitinfo.unittype"),
                    "exclude_filter_function": lambda data: "etsiunitinfo" not in data
                }
            },

            # Colorcontrol
            # colorcontrol: { supported_modes: '5', current_mode: '1', hue: '35', saturation: '214', temperature: '' },
            "ha_colorcontrol_current_mode": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "colorcontrol.current_mode"),
                    "exclude_filter_function": lambda data: "colorcontrol" not in data
                }
            },
            "ha_colorcontrol_hue": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "colorcontrol.hue"),
                    "exclude_filter_function": lambda data: "colorcontrol" not in data
                }
            },
            "ha_colorcontrol_saturation": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "colorcontrol.saturation"),
                    "exclude_filter_function": lambda data: "colorcontrol" not in data
                }
            },
            "ha_colorcontrol_temperature": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "colorcontrol.temperature"),
                    "exclude_filter_function": lambda data: "colorcontrol" not in data
                }
            },

            # Alarm
            "ha_alert": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": get_ha_alert_state,
                    "exclude_filter_function": lambda data: "alert" not in data
                }
            },

            # Heating
            "ha_heating_tist": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": lambda data: (
                        avm_temp_map(force_int(data, "hkr.tist"), 0, 120, 0, 60)
                    ),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.tist")
                }
            },
            "ha_heating_tsoll": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": lambda data: (
                        avm_temp_map(force_int(data, "hkr.tsoll"), 16, 56, 8, 28)
                    ),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.tsoll")
                }
            },
            "ha_heating_komfort": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": lambda data: (
                        avm_temp_map(force_int(data, "hkr.komfort"), 16, 56, 8, 28)
                    ),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.komfort")
                }
            },
            "ha_heating_absenk": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": lambda data: (
                        avm_temp_map(force_int(data, "hkr.absenk"), 16, 56, 8, 28)
                    ),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.absenk")
                }
            },
            "ha_heating_lock": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.lock"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.lock")
                }
            },
            "ha_heating_devicelock": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.devicelock"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.devicelock")
                }
            },
            "ha_heating_errorcode": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.errorcode"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.errorcode")
                }
            },
            "ha_heating_windowopenactiv": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.windowopenactiv"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.windowopenactiv")
                }
            },
            "ha_heating_windowopenactiveendtime": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.windowopenactiveendtime"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.windowopenactiveendtime")
                }
            },
            "ha_heating_boostactive": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.boostactive"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.boostactive")
                }
            },
            "ha_heating_boostactiveendtime": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.boostactiveendtime"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.boostactiveendtime")
                }
            },
            "ha_heating_batterylow": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.batterylow"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.batterylow")
                }
            },
            "ha_heating_battery": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.battery"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.battery")
                }
            },
            "ha_heating_nextchange_endperiod": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.nextchange.endperiod"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.nextchange.endperiod")
                }
            },
            "ha_heating_nextchange_tchange": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": float,
                    "tags_function": _device_tags,
                    "value_function": lambda data: (
                        avm_temp_map(force_int(data, "hkr.nextchange.tchange"), 16, 56, 8, 28)
                    ),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.nextchange.tchange")
                }
            },
            "ha_heating_summeractive": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.summeractive"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.summeractive")
                }
            },
            "ha_heating_holidayactive": {
                "data_path": "devicelist.device",
                "type": list,
                "next": {
                    "type": int,
                    "tags_function": _device_tags,
                    "value_function": lambda data: force_int(data, "hkr.holidayactive"),
                    "exclude_filter_function": lambda data: missing_hkr_value(data, "hkr.holidayactive")
                }
            },
        }
    })
