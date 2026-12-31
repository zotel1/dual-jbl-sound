"""Pure, fail-closed nftables containment plans for a future AirPlay run."""

from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass


class ContainmentError(RuntimeError):
    """Represent an invalid or unverified temporary AirPlay containment state."""


@dataclass(frozen=True)
class AirPlayContainmentPlan:
    """Describe only the owned inet table and exact AirPlay traffic boundary."""

    table_name: str
    chain_name: str
    interface: str
    peer_ipv4: str
    local_ipv4: str
    tcp_port: int
    udp_port_base: int
    udp_port_range: int

    def __post_init__(self) -> None:
        """Validate names, addresses, and bounded port ranges before rendering."""
        pattern = r"[A-Za-z0-9_]{1,40}"
        if not isinstance(self.table_name, str) or not re.fullmatch(pattern, self.table_name):
            raise ContainmentError("Containment table name is invalid.")
        if not isinstance(self.chain_name, str) or not re.fullmatch(pattern, self.chain_name):
            raise ContainmentError("Containment chain name is invalid.")
        if not isinstance(self.interface, str) or not re.fullmatch(
            r"[A-Za-z0-9_.:-]{1,15}", self.interface
        ):
            raise ContainmentError("Containment interface is invalid.")
        for label, value in (("peer", self.peer_ipv4), ("local", self.local_ipv4)):
            try:
                address = ipaddress.ip_address(value)
            except ValueError as error:
                raise ContainmentError(f"Containment {label} address is invalid.") from error
            if address.version != 4:
                raise ContainmentError("Containment addresses must be IPv4.")
        if type(self.tcp_port) is not int or not 1024 <= self.tcp_port <= 65535:
            raise ContainmentError("Containment TCP port is invalid.")
        if type(self.udp_port_base) is not int or not 1024 <= self.udp_port_base <= 65535:
            raise ContainmentError("Containment UDP base port is invalid.")
        if type(self.udp_port_range) is not int or not 10 <= self.udp_port_range <= 32:
            raise ContainmentError("Containment UDP range is invalid.")
        if self.udp_port_base + self.udp_port_range - 1 > 65535:
            raise ContainmentError("Containment UDP range exceeds the valid port space.")
        if self.table_name == self.chain_name:
            raise ContainmentError("Containment table and chain names must differ.")

    @property
    def udp_last_port(self) -> int:
        """Return the inclusive final UDP port in the bounded range."""
        return self.udp_port_base + self.udp_port_range - 1

    def render(self) -> str:
        """Render an additive nft script affecting only the owned table."""
        return "\n".join(
            (
                f"add table inet {self.table_name}",
                f"add chain inet {self.table_name} {self.chain_name} {{ "
                "type filter hook input priority filter; policy accept; }}",
                self._rule("tcp", f"tcp dport {self.tcp_port}", "accept", "tcp_accept"),
                self._rule(
                    "udp",
                    f"udp dport {{ {self.udp_port_base}-{self.udp_last_port} }}",
                    "accept",
                    "udp_accept",
                ),
                self._rule("tcp", f"tcp dport {self.tcp_port}", "drop", "tcp_drop"),
                self._rule(
                    "udp",
                    f"udp dport {{ {self.udp_port_base}-{self.udp_last_port} }}",
                    "drop",
                    "udp_drop",
                ),
                "",
            )
        )

    def expected_rule_signatures(self) -> tuple[str, ...]:
        """Return stable rule markers used to reject missing or extra rules."""
        return tuple(
            f"dual-jbl-sound:{name}"
            for name in ("tcp_accept", "udp_accept", "tcp_drop", "udp_drop")
        )

    def _rule(self, protocol: str, port_expression: str, action: str, marker: str) -> str:
        """Render one exact rule with an owned marker and no unrelated matches."""
        prefix = (
            f"add rule inet {self.table_name} {self.chain_name} "
            f'iifname "{self.interface}" ip saddr {self.peer_ipv4} '
            f"ip daddr {self.local_ipv4} "
            if action == "accept"
            else f"add rule inet {self.table_name} {self.chain_name} "
        )
        if action == "drop":
            prefix = f"add rule inet {self.table_name} {self.chain_name} "
        return f'{prefix}{port_expression} {action} comment "dual-jbl-sound:{marker}"'


@dataclass(frozen=True)
class ContainmentSnapshot:
    """Represent the exact read-only firewall and route observations."""

    family: str
    table_name: str
    chain_name: str
    chain_type: str
    chain_hook: str
    chain_policy: str
    rule_markers: tuple[str, ...]
    interface: str
    local_ipv4: str
    peer_ipv4: str


def verify_containment(plan: AirPlayContainmentPlan, snapshot: ContainmentSnapshot) -> None:
    """Accept only an exact owned table, chain, rule set, interface, and route."""
    expected = set(plan.expected_rule_signatures())
    if (
        snapshot.family != "inet"
        or snapshot.table_name != plan.table_name
        or snapshot.chain_name != plan.chain_name
        or snapshot.chain_type != "filter"
        or snapshot.chain_hook != "input"
        or snapshot.chain_policy != "accept"
        or snapshot.interface != plan.interface
        or snapshot.local_ipv4 != plan.local_ipv4
        or snapshot.peer_ipv4 != plan.peer_ipv4
        or len(snapshot.rule_markers) != len(expected)
        or set(snapshot.rule_markers) != expected
    ):
        raise ContainmentError("AirPlay containment snapshot is not exact.")


def canonical_json(value: object) -> str:
    """Serialize one parsed nft JSON value deterministically for strict tests."""
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError) as error:
        raise ContainmentError("Containment snapshot contains unsupported JSON.") from error
