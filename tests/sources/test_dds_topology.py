# Copyright 2026 SURF.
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

"""Tests for amiss.sources.dds_topology: DDS proxy JSON -> reconciliation DTOs (mocked HTTP)."""

import json
from unittest.mock import patch

import pytest

from amiss.sources import dds_topology

STP_JSON = json.dumps(
    [
        {"id": "urn:ogf:network:dom:portA", "labelGroup": "1-10", "name": "Port A"},
        {"labelGroup": "1-20", "name": "no id here"},  # malformed: skipped
    ]
).encode()

SDP_JSON = json.dumps(
    [
        {"stpAId": "urn:ogf:network:dom:portA", "stpZId": "urn:ogf:network:dom:portB"},
        {"stpAId": "urn:ogf:network:dom:only-a"},  # incomplete pair: skipped
    ]
).encode()


def test_fetch_dds_stps_parses_and_skips_malformed():
    with patch.object(dds_topology, "get_dds_proxy_stps", return_value=STP_JSON):
        stps = dds_topology.fetch_dds_stps()
    assert [s.stp_id for s in stps] == ["urn:ogf:network:dom:portA"]
    assert stps[0].vlan_range == "1-10" and stps[0].description == "Port A"


def test_fetch_dds_sdps_parses_and_skips_incomplete():
    with patch.object(dds_topology, "get_dds_proxy_sdps", return_value=SDP_JSON):
        sdps = dds_topology.fetch_dds_sdps()
    assert len(sdps) == 1
    assert (sdps[0].stp_a_id, sdps[0].stp_z_id) == ("urn:ogf:network:dom:portA", "urn:ogf:network:dom:portB")


@pytest.mark.parametrize("raw", [None, b"<html>", b"{}"], ids=["fetch-failed", "bad-json", "not-a-list"])
def test_fetch_dds_stps_none_on_failure(raw):
    with patch.object(dds_topology, "get_dds_proxy_stps", return_value=raw):
        assert dds_topology.fetch_dds_stps() is None


@pytest.mark.parametrize("raw", [None, b"<html>", b"{}"], ids=["fetch-failed", "bad-json", "not-a-list"])
def test_fetch_dds_sdps_none_on_failure(raw):
    with patch.object(dds_topology, "get_dds_proxy_sdps", return_value=raw):
        assert dds_topology.fetch_dds_sdps() is None


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        pytest.param("2026-12-02T09:17:49Z", "2026-12-02 09:17:49", id="utc"),
        pytest.param("2026-12-02T10:17:49+01:00", "2026-12-02 09:17:49", id="other-offset-converted-to-utc"),
        pytest.param("2026-12-02T09:17:49.123456Z", "2026-12-02 09:17:49", id="fraction-dropped"),
        pytest.param("2026-12-02T09:17:49", "2026-12-02 09:17:49", id="no-zone-is-utc"),
        pytest.param("0001-01-01T00:00:00+01:00", None, id="below-the-range-once-in-utc"),
        pytest.param("2026-13-45T00:00:00", None, id="not-a-valid-date-time"),
        pytest.param("20261202", None, id="date-digits-are-a-number-not-a-time"),
        pytest.param("2026-12-02", None, id="date-without-time"),
        pytest.param(42, None, id="json-number"),
        pytest.param(None, None, id="null"),
    ],
)
def test_fetch_dds_topologies_gives_the_version_only_when_it_is_a_date_time(version, expected):
    raw = json.dumps([{"id": "urn:ogf:network:dom:2026:topo", "name": "Topo", "version": version}]).encode()
    with patch.object(dds_topology, "get_dds_proxy_topologies", return_value=raw):
        topologies = dds_topology.fetch_dds_topologies()
    assert [(t.object_id, t.version) for t in topologies] == [("urn:ogf:network:dom:2026:topo", expected)]
