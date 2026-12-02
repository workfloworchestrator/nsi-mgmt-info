# Copyright 2024-2026 SURF.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Fetch the DDS-proxy topology as plain reconciliation DTOs.

Uses amiss/dds.py's proxy fetch helpers to map the DDS proxy JSON into ``DdsStp``/``DdsSdp`` for live
reconciliation against the WFO. Each fetch returns ``None`` on failure so the reconciler can tell a
failed source apart from an empty one.
"""

import json
from datetime import UTC, datetime

import structlog

from amiss.dds import (
    get_dds_proxy_nsas,
    get_dds_proxy_sdps,
    get_dds_proxy_stps,
    get_dds_proxy_switching_services,
    get_dds_proxy_topologies,
)
from amiss.settings import settings
from amiss.sources.providers import DdsNsa
from amiss.sources.reconcile import DdsNamed, DdsSdp, DdsStp

logger = structlog.get_logger(__name__)


def _parse_list(raw: bytes | None, what: str) -> list | None:
    """Parse a DDS proxy JSON body into a list, or ``None`` on failure."""
    if raw is None:
        return None
    try:
        items = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as e:
        logger.warning("cannot parse DDS proxy response", what=what, error=str(e))
        return None
    if not isinstance(items, list):
        logger.warning("DDS proxy response is not a list", what=what)
        return None
    return items


def _to_dds_stp(item: dict) -> DdsStp | None:
    stp_id = item.get("id")
    return DdsStp(stp_id=stp_id, vlan_range=item.get("labelGroup"), description=item.get("name")) if stp_id else None


def _to_dds_sdp(item: dict) -> DdsSdp | None:
    stp_a, stp_z = item.get("stpAId"), item.get("stpZId")
    return DdsSdp(stp_a_id=stp_a, stp_z_id=stp_z) if stp_a and stp_z else None


def _version_date(value: object) -> str | None:
    """Format a DDS document version as 'YYYY-MM-DD HH:MM:SS' UTC; ``None`` unless it is a date-time.

    A value without a zone is read as UTC.
    """
    if not isinstance(value, str) or "T" not in value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.replace(tzinfo=parsed.tzinfo or UTC).astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError):  # astimezone overflows at the ends of the date range
        return None


def _to_dds_named(item: dict) -> DdsNamed | None:
    object_id = item.get("id")
    if not object_id:
        return None
    return DdsNamed(object_id=object_id, name=item.get("name"), version=_version_date(item.get("version")))


def _fetch_named(raw: bytes | None, what: str) -> list[DdsNamed] | None:
    items = _parse_list(raw, what)
    return None if items is None else [named for item in items if (named := _to_dds_named(item))]


def fetch_dds_topologies() -> list[DdsNamed] | None:
    """Fetch the DDS-proxy topologies, or ``None`` on failure."""
    return _fetch_named(get_dds_proxy_topologies(settings.NSI_DDS_PROXY_URL), "topologies")


def fetch_dds_switching_services() -> list[DdsNamed] | None:
    """Fetch the DDS-proxy switching services, or ``None`` on failure."""
    return _fetch_named(get_dds_proxy_switching_services(settings.NSI_DDS_PROXY_URL), "switching services")


def fetch_dds_stps() -> list[DdsStp] | None:
    """Fetch the DDS-proxy STP topology, or ``None`` on failure."""
    items = _parse_list(get_dds_proxy_stps(settings.NSI_DDS_PROXY_URL), "STPs")
    return None if items is None else [stp for item in items if (stp := _to_dds_stp(item))]


def _to_dds_nsa(item: dict) -> DdsNsa | None:
    nsa_id = item.get("id")
    return (
        DdsNsa(
            nsa_id=nsa_id,
            name=item.get("name"),
            roles=item.get("roles") or [],
            peers_with=item.get("peersWith") or [],
        )
        if nsa_id
        else None
    )


def fetch_dds_nsas() -> list[DdsNsa] | None:
    """Fetch every NSA the DDS knows, or ``None`` on failure."""
    items = _parse_list(get_dds_proxy_nsas(settings.NSI_DDS_PROXY_URL), "network service agents")
    return None if items is None else [nsa for item in items if (nsa := _to_dds_nsa(item))]


def fetch_dds_sdps() -> list[DdsSdp] | None:
    """Fetch the DDS-proxy SDP topology (STP-pair only), or ``None`` on failure."""
    items = _parse_list(get_dds_proxy_sdps(settings.NSI_DDS_PROXY_URL), "SDPs")
    return None if items is None else [sdp for item in items if (sdp := _to_dds_sdp(item))]
