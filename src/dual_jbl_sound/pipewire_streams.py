"""Read-only PipeWire stream observations used by owned route adapters."""

from __future__ import annotations

import json
from typing import Any

from dual_jbl_sound.ports import AudioAdapterError, RouteRuntimeResource


class PipeWireStreamInspectionMixin:
    """Inspect stream ownership and resolved endpoint targets without mutation."""

    def _stream_endpoint_matches(self, kind: str, module_id: int, target: str) -> bool:
        """Check one endpoint's owner module and resolved target identity."""
        matches = [
            row
            for row in self._json_list(["pactl", "-f", "json", "list", kind])
            if self._owner_module(row) == module_id and self._stream_target(row, kind) == target
        ]
        return len(matches) == 1 and self._stream_properties_safe(matches[0])

    @staticmethod
    def _stream_properties_safe(row: dict[str, Any]) -> bool:
        """Reject an observed stream that disables no-fallback safeguards."""
        properties = row.get("properties")
        if not isinstance(properties, dict):
            return True
        for key in ("node.dont-reconnect", "node.dont-fallback"):
            if key in properties and str(properties[key]).lower() not in {"true", "1"}:
                return False
        return str(properties.get("channel_map", "mono")) == "mono"

    def _streams_owned_by_resources(
        self, resources: tuple[RouteRuntimeResource, ...]
    ) -> bool:
        """Detect endpoint streams owned by any known module ID."""
        module_ids = {
            resource.module_id for resource in resources if resource.module_id is not None
        }
        if not module_ids:
            return False
        return any(
            self._owner_module(row) in module_ids
            for kind in ("sink-inputs", "source-outputs")
            for row in self._json_list(["pactl", "-f", "json", "list", kind])
        )

    def _streams_owned_by_name(self, sink_name: str) -> bool:
        """Detect endpoint records that still mention the generated monitor."""
        return any(
            sink_name in json.dumps(row, sort_keys=True)
            for kind in ("sink-inputs", "source-outputs")
            for row in self._json_list(["pactl", "-f", "json", "list", kind])
        )

    def _json_list(self, command: list[str]) -> list[dict[str, Any]]:
        """Read a bounded Pulse JSON list and reject malformed observations."""
        result = self._run_command(command, "Could not inspect L/R streams")
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise AudioAdapterError("Could not inspect L/R streams: invalid JSON.") from error
        if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
            raise AudioAdapterError("Could not inspect L/R streams: invalid JSON shape.")
        return payload

    @staticmethod
    def _owner_module(row: dict[str, Any]) -> int | None:
        """Read an owner module ID from the pulse property map."""
        properties = row.get("properties")
        if isinstance(properties, dict):
            value = properties.get("pulse.module.id")
            if type(value) is int and value >= 0:
                return value
            if isinstance(value, str) and value.isdigit():
                return int(value)
        value = row.get("owner_module", row.get("module"))
        return value if type(value) is int and value >= 0 else None

    def _stream_target(self, row: dict[str, Any], kind: str) -> str | None:
        """Read a resolved source/sink name from supported Pulse JSON shapes."""
        key = "sink" if kind == "sink-inputs" else "source"
        value = row.get(key)
        resolved = value if isinstance(value, str) else None
        if type(value) is int:
            list_name = "sinks" if key == "sink" else "sources"
            for endpoint in self._json_list(["pactl", "-f", "json", "list", list_name]):
                if endpoint.get("index") == value and isinstance(endpoint.get("name"), str):
                    resolved = endpoint["name"]
                    break
        if resolved is not None:
            return resolved
        return None
