"""Read-only nftables and route snapshots for the AirPlay containment gate."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from dual_jbl_sound.airplay_containment import (
    AirPlayContainmentPlan,
    ContainmentError,
    ContainmentSnapshot,
)


class ContainmentCommandRunner(Protocol):
    """Run one fixed read-only command with a bounded timeout."""

    def __call__(
        self,
        args: list[str],
        *,
        capture_output: bool,
        check: bool,
        shell: bool,
        text: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[str]:
        """Return one completed command without shell interpretation."""


@dataclass(frozen=True)
class _NetworkSnapshot:
    """Hold the exact interface/address/peer route values from read-only JSON."""

    interface: str
    local_ipv4: str
    peer_ipv4: str


class NftContainmentReader:
    """Read one owned nft table and peer route without mutating the host."""

    def __init__(
        self,
        runner: ContainmentCommandRunner = subprocess.run,
        nft_path: str = "/usr/sbin/nft",
        ip_path: str = "/usr/bin/ip",
        timeout_seconds: float = 2.0,
    ) -> None:
        """Configure fixed absolute commands and a positive bounded timeout."""
        if not isinstance(nft_path, str) or not nft_path.startswith("/"):
            raise ValueError("nft_path must be absolute.")
        if not isinstance(ip_path, str) or not ip_path.startswith("/"):
            raise ValueError("ip_path must be absolute.")
        if not 0 < timeout_seconds <= 5:
            raise ValueError("timeout_seconds must be greater than 0 and at most 5.")
        self._runner = runner
        self._nft_path = nft_path
        self._ip_path = ip_path
        self._timeout = timeout_seconds

    def read(self, plan: AirPlayContainmentPlan) -> ContainmentSnapshot:
        """Read and parse the exact table, interface address, and peer route."""
        nft = self._run([self._nft_path, "-j", "list", "table", "inet", plan.table_name])
        address = self._run([self._ip_path, "-j", "address", "show", "dev", plan.interface])
        route = self._run([self._ip_path, "-j", "route", "get", plan.peer_ipv4])
        table, chain, signatures = self._parse_nft(nft, plan)
        network = self._parse_network(address, route, plan)
        return ContainmentSnapshot(
            "inet",
            table["name"],
            chain["name"],
            chain["type"],
            chain["hook"],
            chain["prio"],
            chain["policy"],
            tuple(signatures),
            network.interface,
            network.local_ipv4,
            network.peer_ipv4,
        )

    def _run(self, args: list[str]) -> Any:
        """Run one fixed read-only command and parse bounded JSON output."""
        try:
            result = self._runner(
                args,
                capture_output=True,
                check=False,
                shell=False,
                text=True,
                timeout=self._timeout,
            )
        except (
            FileNotFoundError,
            PermissionError,
            OSError,
            subprocess.TimeoutExpired,
            UnicodeError,
        ) as error:
            raise ContainmentError("Containment read-only command failed safely.") from error
        if (
            result.returncode != 0
            or not isinstance(result.stdout, str)
            or len(result.stdout.encode()) > 1_048_576
        ):
            raise ContainmentError("Containment read-only command returned unusable data.")
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise ContainmentError("Containment command returned invalid JSON.") from error

    @staticmethod
    def _parse_nft(
        payload: Any, plan: AirPlayContainmentPlan
    ) -> tuple[dict[str, object], dict[str, object], list[tuple[str, str]]]:
        """Parse one exact nft JSON table, base chain, and ordered rules."""
        if not isinstance(payload, Mapping) or not isinstance(payload.get("nftables"), list):
            raise ContainmentError("Containment nft JSON shape is invalid.")
        table: dict[str, object] | None = None
        chain: dict[str, object] | None = None
        rule_items: list[Mapping[str, Any]] = []
        for item in payload["nftables"]:
            if not isinstance(item, Mapping):
                raise ContainmentError("Containment nft JSON item is invalid.")
            if isinstance(item.get("table"), Mapping):
                candidate = item["table"]
                if (
                    table is not None
                    or candidate.get("family") != "inet"
                    or candidate.get("name") != plan.table_name
                    or "flags" in candidate
                ):
                    raise ContainmentError("Containment table snapshot is ambiguous.")
                table = {"family": candidate.get("family"), "name": candidate.get("name")}
            if isinstance(item.get("chain"), Mapping):
                candidate = item["chain"]
                if (
                    chain is not None
                    or candidate.get("family") != "inet"
                    or candidate.get("table") != plan.table_name
                    or candidate.get("name") != plan.chain_name
                ):
                    raise ContainmentError("Containment chain snapshot is ambiguous.")
                chain = {
                    "name": candidate.get("name"),
                    "type": candidate.get("type"),
                    "hook": candidate.get("hook"),
                    "prio": candidate.get("prio"),
                    "policy": candidate.get("policy"),
                }
            if isinstance(item.get("rule"), Mapping):
                rule_items.append(item["rule"])
        signatures: list[tuple[str, str]] = []
        for rule in rule_items:
            if (
                rule.get("family") != "inet"
                or rule.get("table") != plan.table_name
                or rule.get("chain") != plan.chain_name
                or not isinstance(rule.get("expr"), list)
            ):
                raise ContainmentError("Containment rule ownership is invalid.")
            comment = rule.get("comment")
            if not isinstance(comment, str) or not isinstance(rule.get("expr"), list):
                raise ContainmentError("Containment rule comment is missing.")
            signatures.append(
                (comment, json.dumps(rule["expr"], sort_keys=True, separators=(",", ":")))
            )
        if table is None or chain is None or len(signatures) != 4:
            raise ContainmentError("Containment nft snapshot is incomplete.")
        if any(not isinstance(value, str) for value in table.values()) or any(
            not isinstance(value, str) for key, value in chain.items() if key != "prio"
        ) or type(chain.get("prio")) is not int or chain.get("prio") != 0:
            raise ContainmentError("Containment nft snapshot has invalid fields.")
        return table, chain, signatures

    @staticmethod
    def _parse_network(address: Any, route: Any, plan: AirPlayContainmentPlan) -> _NetworkSnapshot:
        """Require the planned interface address and exact peer route source."""
        if (
            not isinstance(address, list)
            or len(address) != 1
            or not isinstance(address[0], Mapping)
        ):
            raise ContainmentError("Containment interface snapshot is ambiguous.")
        interface = address[0].get("ifname")
        if (
            interface != plan.interface
            or address[0].get("operstate") != "UP"
            or "UP" not in address[0].get("flags", [])
            or not isinstance(address[0].get("addr_info"), list)
        ):
            raise ContainmentError("Containment interface snapshot is invalid.")
        ipv4 = [
            item.get("local")
            for item in address[0]["addr_info"]
            if isinstance(item, Mapping) and item.get("family") == "inet"
        ]
        if ipv4 != [plan.local_ipv4]:
            raise ContainmentError("Containment local IPv4 snapshot is not exact.")
        if not isinstance(route, list) or len(route) != 1 or not isinstance(route[0], Mapping):
            raise ContainmentError("Containment peer route snapshot is ambiguous.")
        if (
            route[0].get("dst") != plan.peer_ipv4
            or route[0].get("dev") != plan.interface
            or route[0].get("prefsrc") != plan.local_ipv4
            or "gateway" in route[0]
        ):
            raise ContainmentError("Containment peer route does not match the plan.")
        return _NetworkSnapshot(plan.interface, plan.local_ipv4, plan.peer_ipv4)


class NftContainmentGate:
    """Revalidate the read-only nft and network snapshot on every supervisor check."""

    def __init__(self, plan: AirPlayContainmentPlan, reader: NftContainmentReader) -> None:
        """Configure one immutable plan and injected read-only reader."""
        self._plan = plan
        self._reader = reader

    def verified(self) -> bool:
        """Return true only when a fresh exact snapshot passes all checks."""
        try:
            from dual_jbl_sound.airplay_containment import verify_containment

            verify_containment(self._plan, self._reader.read(self._plan))
        except (ContainmentError, KeyError, TypeError, ValueError):
            return False
        return True
