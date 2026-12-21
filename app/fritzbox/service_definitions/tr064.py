#!/usr/bin/env python3
#
# app/fritzbox/service_definitions/tr064.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

from gillbates_fritzbox_client.model import FritzBoxLinkTypes

from app.fritzbox.service_definitions import tr064_services

read_interval = 60

tr064_services.extend([
    {
        "name": "WANCommonIFC",
        "interval": read_interval,
        "actions": [
            "GetAddonInfos",
            "GetCommonLinkProperties"
        ],
        "value_instances": {
            "NewByteSendRate": "sendrate:int",
            "NewByteReceiveRate": "receiverate:int",
            "NewX_AVM_DE_TotalBytesSent64": "totalbytessent:int",
            "NewX_AVM_DE_TotalBytesReceived64": "totalbytesreceived:int",
            "NewLayer1DownstreamMaxBitRate": "downstreammax:int",
            "NewLayer1UpstreamMaxBitRate": "upstreammax:int",
            "NewPhysicalLinkStatus": "physicallinkstatus:str",
            "NewX_AVM_DE_WANAccessType": "physicallinktype:str"
        }
    },
    {
        "name": "WANIPConn",
        "interval": read_interval,
        "actions": [
            "GetStatusInfo",
            "X_AVM_DE_GetExternalIPv6Address",
            "X_AVM_DE_GetIPv6Prefix"
        ],
        "value_instances": {
            "NewUptime": "linkuptime:int",
            "NewConnectionStatus": "connection_status:str",
            "NewLastConnectionError": "last_connection_error:str",
            "NewExternalIPv6Address": "external_ipv6:str",
            "NewIPv6Prefix": "ipv6_prefix:str",
            "NewPrefixLength": "ipv6_prefix_length:int"
        }
    },
    {
        "name": "WANCommonInterfaceConfig:1",
        "interval": read_interval,
        "actions": ["GetCommonLinkProperties"],
        "value_instances": {
            "NewLayer1DownstreamMaxBitRate": "downstreamphysicalmax:int",
            "NewLayer1UpstreamMaxBitRate": "upstreamphysicalmax:int"
        }
    },
    {
        "name": "DeviceInfo",
        "interval": read_interval,
        "actions": ["GetInfo"],
        "value_instances": {
            "NewUpTime": "systemuptime:int",
            "NewDescription": "description:str",
            "NewSerialNumber": "serialnumber:str",
            "NewModelName": "model:str",
            "NewSoftwareVersion": "softwareversion:str",
        },
    },
    {
        "name": "LANEthernetInterfaceConfig:1",
        "interval": read_interval,
        "actions": ["GetStatistics"],
        "value_instances": {
            "NewBytesReceived": "lan_totalbytesreceived:int",
            "NewBytesSent": "lan_totalbytessent:int"
        }
    },
    {
        "name": "WANDSLInterfaceConfig",
        "interval": read_interval,
        "actions": [
            "GetInfo",
            "GetStatisticsTotal",
            "X_AVM-DE_GetDSLInfo"
        ],
        "link_type": FritzBoxLinkTypes.DSL,
        "value_instances": {
            "NewDownstreamMaxRate": "maxBitRate_downstream:int",
            "NewUpstreamMaxRate": "maxBitRate_upstream:int",
            "NewDownstreamCurrRate": "downstream_dsl_sync_max:int",
            "NewUpstreamCurrRate": "upstream_dsl_sync_max:int",
            "NewDownstreamNoiseMargin": "snr_downstream:int",
            "NewUpstreamNoiseMargin": "snr_upstream:int",
            "NewDownstreamAttenuation": "attenuation_downstream:int",
            "NewUpstreamAttenuation": "attenuation_upstream:int",
            "NewSeverelyErroredSecs": "severely_errored_seconds:int",
            "NewErroredSecs": "errored_seconds:int",
            "NewCRCErrors": "crc_errors:int",
            "NewDownstreamPower": "power_downstream:int",
            "NewUpstreamPower": "power_upstream:int"
        }
    },
    {
        "name": "UserInterface:1",
        "interval": read_interval,
        "actions": ["GetInfo"],
        "value_instances": {
            "NewUpgradeAvailable": "upgrade_available:bool",
            "NewX_AVM-DE_UpdateState": "update_state:str"
        }
    },
    {
        "name": "WANPPPConnection:1",
        "interval": read_interval,
        "actions": ["GetInfo"],
        "link_type": FritzBoxLinkTypes.DSL,
        "value_instances": {
            "NewExternalIPAddress": "external_ip:str",
            "NewLastAuthErrorInfo": "last_auth_error:str",
            "NewPPPoEACName": "remote_pop:str",
            "NewUptime": "physical_linkuptime:int",
            "NewConnectionStatus": "physical_connection_status:str",
            "NewLastConnectionError": "last_connection_error:str"
        }
    },
    {
        "name": "WANIPConnection:1",
        "interval": read_interval,
        "actions": ["GetInfo"],
        "link_type": FritzBoxLinkTypes.Cable,
        "value_instances": {
            "NewExternalIPAddress": "external_ip:str",
            "NewUptime": "physical_linkuptime:int",
            "NewConnectionStatus": "physical_connection_status:str",
            "NewLastConnectionError": "last_connection_error:str"
        }
    },
    {
        "name": "LANHostConfigManagement",
        "interval": read_interval,
        "actions": ["GetInfo"],
        "value_instances": {
            "NewDNSServers": "internal_dns_servers:str"
        }
    },
    {
        "name": "WLANConfiguration:1",
        "interval": read_interval,
        "actions": [
            "GetInfo",
            "GetTotalAssociations"
        ],
        "value_instances": {
            "NewStatus": "wlan1_status:str",
            "NewChannel": "wlan1_channel:int",
            "NewSSID": "wlan1_ssid:str",
            "NewStandard": "wlan1_802.11_standard:str",
            "NewTotalAssociations": "wlan1_associations:int"
        }
    },
    {
        "name": "WLANConfiguration:2",
        "interval": read_interval,
        "actions": [
            "GetInfo",
            "GetTotalAssociations"
        ],
        "value_instances": {
            "NewStatus": "wlan2_status:str",
            "NewChannel": "wlan2_channel:int",
            "NewSSID": "wlan2_ssid:str",
            "NewStandard": "wlan2_802.11_standard:str",
            "NewTotalAssociations": "wlan2_associations:int"
        }
    },
    {
        "name": "WLANConfiguration:3",
        "interval": read_interval,
        "actions": [
            "GetInfo",
            "GetTotalAssociations"
        ],
        "value_instances": {
            "NewStatus": "wlan3_status:str",
            "NewChannel": "wlan3_channel:int",
            "NewSSID": "wlan3_ssid:str",
            "NewStandard": "wlan3_802.11_standard:str",
            "NewTotalAssociations": "wlan3_associations:int"
        }
    },
    {
        "name": "WLANConfiguration:4",
        "interval": read_interval,
        "description": "WiFi 6E / WiFi 7 (4th WLAN radio)",
        "actions": [
            "GetInfo",
            "GetTotalAssociations"
        ],
        "value_instances": {
            "NewStatus": "wlan4_status:str",
            "NewChannel": "wlan4_channel:int",
            "NewSSID": "wlan4_ssid:str",
            "NewStandard": "wlan4_802.11_standard:str",
            "NewTotalAssociations": "wlan4_associations:int"
        }
    },
    {
        "name": "X_AVM-DE_RemoteAccess",
        "interval": read_interval,
        "actions": ["GetDDNSInfo"],
        "value_instances": {
            "NewEnabled": "ddns_enabled:bool",
            "NewProviderName": "ddns_provider_name:str",
            "NewDomain": "ddns_domain:str",
            "NewStatusIPv4": "ddns_status_ipv4:str",
            "NewStatusIPv6": "ddns_status_ipv6:str",
            "NewMode": "ddns_mode:str"
        }
    },
    {
        "name": "X_AVM-DE_MyFritz",
        "interval": read_interval,
        "actions": ["GetInfo"],
        "value_instances": {
            "NewHostName": "myfritz_host_name:str"
        }
    }
])
