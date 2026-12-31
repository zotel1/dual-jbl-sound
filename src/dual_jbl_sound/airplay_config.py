"""Pure, allowlisted Shairport Sync session configuration models."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePath


class AirPlayConfigError(ValueError):
    """Indicate invalid or unsafe AirPlay receiver configuration."""


@dataclass(frozen=True)
class AirPlayReceiverConfig:
    """Represent one private AirPlay 1 candidate configuration."""

    name: str
    interface: str
    password: str = field(repr=False)
    port: int = 5000
    udp_port_base: int = 6001
    udp_port_range: int = 10

    def __post_init__(self) -> None:
        """Validate values before they can enter a rendered configuration."""
        if not isinstance(self.name, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9 _.:-]{0,49}", self.name
        ):
            raise AirPlayConfigError("AirPlay name must be 1-50 safe ASCII characters.")
        if not isinstance(self.interface, str) or not re.fullmatch(
            r"[A-Za-z0-9_.:-]{1,15}", self.interface
        ):
            raise AirPlayConfigError("AirPlay interface must be a safe Linux interface name.")
        if (
            not isinstance(self.password, str)
            or
            len(self.password) < 12
            or len(self.password) > 128
            or not re.fullmatch(r"[A-Za-z0-9!#$%&'*+,./:;<=>?@\[\]^_`{|}~-]+", self.password)
            or not re.search(r"[A-Z]", self.password)
            or not re.search(r"[a-z]", self.password)
            or not re.search(r"[0-9]", self.password)
            or not re.search(r"[^A-Za-z0-9]", self.password)
        ):
            raise AirPlayConfigError(
                "AirPlay password must be 12-128 safe ASCII characters with mixed classes."
            )
        if type(self.port) is not int or not 1024 <= self.port <= 65535:
            raise AirPlayConfigError("AirPlay port must be an integer from 1024 to 65535.")
        if type(self.udp_port_base) is not int or not 1024 <= self.udp_port_base <= 65535:
            raise AirPlayConfigError("UDP base port must be an integer from 1024 to 65535.")
        if type(self.udp_port_range) is not int or not 10 <= self.udp_port_range <= 32:
            raise AirPlayConfigError("UDP port range must be an integer from 10 to 32.")
        if self.udp_port_base + self.udp_port_range - 1 > 65535:
            raise AirPlayConfigError("UDP port range exceeds the valid port space.")


def render_shairport_config(config: AirPlayReceiverConfig) -> str:
    """Render only the allowlisted user-session settings for stdout output."""
    return f"""general = {{
  name = \"{config.name}\";
  interface = \"{config.interface}\";
  password = \"{config.password}\";
  port = {config.port};
  udp_port_base = {config.udp_port_base};
  udp_port_range = {config.udp_port_range};
  output_backend = \"stdout\";
  mdns_backend = \"avahi\";
  playback_mode = \"stereo\";
}};
"""


def build_shairport_argv(config_path: str) -> tuple[str, ...]:
    """Build the fixed receiver argv without shell parsing or secret arguments."""
    if not isinstance(config_path, str):
        raise AirPlayConfigError("AirPlay config path must be an absolute safe path.")
    path = PurePath(config_path)
    if not config_path or not path.is_absolute() or any(char in config_path for char in "\r\n\x00"):
        raise AirPlayConfigError("AirPlay config path must be an absolute safe path.")
    return ("shairport-sync", "-c", config_path, "-o", "stdout")
