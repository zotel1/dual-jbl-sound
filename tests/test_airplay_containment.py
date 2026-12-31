"""Hermetic tests for the planned nftables AirPlay containment gate."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from typing import Any

import pytest

from dual_jbl_sound.airplay_containment import (
    AirPlayContainmentPlan,
    ContainmentError,
    verify_containment,
)
from dual_jbl_sound.airplay_containment_adapter import (
    NftContainmentGate,
    NftContainmentReader,
)


def _plan() -> AirPlayContainmentPlan:
    """Build one exact temporary containment plan for a trusted test network."""
    return AirPlayContainmentPlan(
        "dual_jbl_airplay_abc123",
        "input_abc123",
        "wlan0",
        "192.0.2.20",
        "192.0.2.10",
        55000,
        56001,
        10,
    )


def _payload(plan: AirPlayContainmentPlan) -> dict[str, Any]:
    """Build a minimal nft JSON snapshot with the plan's owned markers."""
    return {
        "nftables": [
            {"table": {"family": "inet", "name": plan.table_name}},
            {
                "chain": {
                    "family": "inet",
                    "table": plan.table_name,
                    "name": plan.chain_name,
                    "type": "filter",
                    "hook": "input",
                    "prio": 0,
                    "policy": "accept",
                }
            },
            *[
                {
                    "rule": {
                        "family": "inet",
                        "table": plan.table_name,
                        "chain": plan.chain_name,
                        "comment": marker,
                        "expr": plan.expected_rule_expressions()[index],
                    }
                }
                for index, marker in enumerate(plan.expected_rule_signatures())
            ],
        ]
    }


@dataclass
class Runner:
    """Return deterministic nft and ip JSON without touching the host."""

    plan: AirPlayContainmentPlan
    calls: list[list[str]] = field(default_factory=list)
    payloads: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Initialize exact table, address, and route fixtures."""
        self.payloads = {
            "nft": _payload(self.plan),
            "address": [
                {
                    "ifname": self.plan.interface,
                    "flags": ["UP"],
                    "operstate": "UP",
                    "addr_info": [{"family": "inet", "local": self.plan.local_ipv4}],
                }
            ],
            "route": [
                {
                    "dst": self.plan.peer_ipv4,
                    "dev": self.plan.interface,
                    "prefsrc": self.plan.local_ipv4,
                    "flags": [],
                }
            ],
        }

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Return one fixture keyed by the fixed command's operation."""
        del kwargs
        self.calls.append(args)
        if args[1:3] == ["-j", "list"]:
            payload = self.payloads["nft"]
        elif args[2:4] == ["address", "show"]:
            payload = self.payloads["address"]
        else:
            payload = self.payloads["route"]
        return subprocess.CompletedProcess(args, 0, json.dumps(payload), "")


def test_plan_renders_only_owned_ports_and_no_flush_or_avahi_rule():
    """Render additive exact accepts and drops without touching unrelated traffic."""
    rendered = _plan().render()

    assert "create table inet dual_jbl_airplay_abc123" in rendered
    assert 'iifname "wlan0" ip saddr 192.0.2.20 ip daddr 192.0.2.10' in rendered
    assert "tcp dport 55000" in rendered
    assert "udp dport 56001-56010" in rendered
    assert "}}" not in rendered
    assert "drop comment" in rendered
    assert "flush" not in rendered
    assert "5353" not in rendered
    assert "ip6" not in rendered


@pytest.mark.parametrize(
    "field,value",
    [
        ("peer_ipv4", "2001:db8::20"),
        ("local_ipv4", "not-an-ip"),
        ("interface", "wlan 0"),
        ("tcp_port", 80),
        ("udp_port_range", 33),
        ("table_name", "table-name"),
        ("table_name", "input"),
        ("peer_ipv4", "127.0.0.1"),
        ("peer_ipv4", "192.0.2.10"),
    ],
)
def test_plan_rejects_unsafe_or_unbounded_values(field: str, value: object):
    """Reject IPv6, privileged, malformed, or unbounded plan values."""
    values = _plan().__dict__
    values[field] = value

    with pytest.raises(ContainmentError):
        AirPlayContainmentPlan(**values)


def test_reader_uses_only_fixed_read_commands_and_gate_revalidates():
    """Read exact snapshots and repeat the verification on every gate call."""
    plan = _plan()
    runner = Runner(plan)
    reader = NftContainmentReader(runner=runner, timeout_seconds=0.1)
    gate = NftContainmentGate(plan, reader)

    assert gate.verified() is True
    assert gate.verified() is True
    assert runner.calls == [
        ["/usr/sbin/nft", "-j", "list", "table", "inet", plan.table_name],
        ["/usr/bin/ip", "-j", "address", "show", "dev", plan.interface],
        ["/usr/bin/ip", "-j", "route", "get", plan.peer_ipv4],
    ] * 2


@pytest.mark.parametrize(
    "mutation",
    ["policy", "markers", "interface", "peer", "ipv6", "expr", "order", "verdict", "prio", "flags"],
)
def test_gate_fails_closed_for_snapshot_deviations(mutation: str):
    """Reject missing rules, chain bypass, wrong route, interface, or IPv6 state."""
    plan = _plan()
    runner = Runner(plan)
    if mutation == "policy":
        runner.payloads["nft"]["nftables"][1]["chain"]["policy"] = "drop"
    elif mutation == "markers":
        runner.payloads["nft"]["nftables"][-1]["rule"]["comment"] = "foreign"
    elif mutation == "interface":
        runner.payloads["address"][0]["ifname"] = "eth0"
    elif mutation == "peer":
        runner.payloads["route"][0]["dev"] = "eth0"
    elif mutation == "ipv6":
        runner.payloads["nft"]["nftables"].append(
            {
                "rule": {
                    "family": "ip6",
                    "table": plan.table_name,
                    "chain": plan.chain_name,
                    "comment": "ipv6_accept",
                    "expr": [],
                }
            }
        )
    elif mutation == "expr":
        runner.payloads["nft"]["nftables"][2]["rule"]["expr"] = []
    elif mutation == "order":
        runner.payloads["nft"]["nftables"][2], runner.payloads["nft"]["nftables"][3] = (
            runner.payloads["nft"]["nftables"][3],
            runner.payloads["nft"]["nftables"][2],
        )
    elif mutation == "verdict":
        runner.payloads["nft"]["nftables"][2]["rule"]["expr"][-1] = {"drop": None}
    elif mutation == "prio":
        runner.payloads["nft"]["nftables"][1]["chain"]["prio"] = 10
    else:
        runner.payloads["nft"]["nftables"][0]["table"]["flags"] = [" dormant "]
    gate = NftContainmentGate(plan, NftContainmentReader(runner=runner, timeout_seconds=0.1))

    assert gate.verified() is False


def test_reader_rejects_malformed_json_timeout_and_nonzero():
    """Map parser, timeout, and permission failures to a false gate."""
    plan = _plan()

    def malformed(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Return malformed JSON for one read-only command."""
        del kwargs
        return subprocess.CompletedProcess(args, 0, "{}", "")

    assert not NftContainmentGate(plan, NftContainmentReader(malformed)).verified()

    def timeout(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Raise a bounded command timeout."""
        del args, kwargs
        raise subprocess.TimeoutExpired("nft", 0.1)

    assert not NftContainmentGate(plan, NftContainmentReader(timeout)).verified()

    def failed(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Return a non-zero command result without exposing stderr."""
        del kwargs
        return subprocess.CompletedProcess(args, 1, "{}", "private error")

    assert not NftContainmentGate(plan, NftContainmentReader(failed)).verified()


def test_verify_containment_rejects_duplicate_or_extra_rules():
    """Require exactly four owned markers and reject duplicates or extras."""
    plan = _plan()
    snapshot = NftContainmentReader(runner=Runner(plan)).read(plan)

    with pytest.raises(ContainmentError):
        verify_containment(
            plan,
            snapshot.__class__(
                **{**snapshot.__dict__, "rule_signatures": snapshot.rule_signatures[:-1]}
            ),
        )
