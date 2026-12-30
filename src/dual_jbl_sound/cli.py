"""Command-line transport for discovery and one local route session."""

from __future__ import annotations

import argparse
import sys

from dual_jbl_sound.application import AudioEngineService, RouteLifecycleError
from dual_jbl_sound.domain import RouteMode
from dual_jbl_sound.pipewire_adapter import PipeWireAudioAdapter
from dual_jbl_sound.route_session import RouteSessionError, RouteSessionManager
from dual_jbl_sound.session_store import SessionStore, SessionStoreError


def _manager() -> RouteSessionManager:
    """Build the real user-session route manager for one CLI process."""
    return RouteSessionManager(PipeWireAudioAdapter(), SessionStore())


def list_sinks() -> None:
    """Discover and print safe human-readable output information."""
    outputs = AudioEngineService(PipeWireAudioAdapter()).discover_outputs()
    print(f"{'NAME':<32} {'STATE':<12} PROFILE")
    print("-" * 64)
    for output in outputs:
        state = output.metadata.get("state", "unknown")
        profile = output.metadata.get("api.bluez5.profile", "local/other")
        print(f"{output.name:<32} {state:<12} {profile}")


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser while keeping route argument validation explicit."""
    parser = argparse.ArgumentParser(prog="dual-jbl-sound")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-sinks")

    start = sub.add_parser("start")
    start.add_argument("--mode", choices=[mode.value for mode in RouteMode], required=True)
    start.add_argument("--a")
    start.add_argument("--b")
    start.add_argument("--left")
    start.add_argument("--right")

    sub.add_parser("status")
    sub.add_parser("stop")
    return parser


def _validate_start_args(args: argparse.Namespace) -> tuple[str, str]:
    """Validate mode-specific arguments before discovery or state mutation."""
    mono_args = (args.a, args.b)
    lr_args = (args.left, args.right)
    if args.mode == RouteMode.MONO.value:
        if any(value is not None for value in lr_args):
            raise RouteSessionError("mono start cannot use --left or --right.")
        if not all(mono_args):
            raise RouteSessionError("start --mode mono requires --a and --b.")
        return args.a, args.b
    if any(value is not None for value in mono_args):
        raise RouteSessionError("lr start cannot use --a or --b.")
    if not all(lr_args):
        raise RouteSessionError("start --mode lr requires --left and --right.")
    raise RouteSessionError("lr routing is not implemented; no route was changed.")


def _cmd_start(args: argparse.Namespace) -> None:
    """Start one verified mono route through the session manager."""
    first, second = _validate_start_args(args)
    manager = _manager()
    manager.start(RouteMode.MONO, first, second)
    sink_name = manager.current_sink_name() or "application-owned temporary sink"
    print(f"Route active: mono ({sink_name})")


def _cmd_status() -> int:
    """Print the persisted route state and return failure for FAILED."""
    status = _manager().status()
    print(status.value.upper())
    return 1 if status.value == "failed" else 0


def _cmd_stop() -> None:
    """Stop the owned route or report an idempotent no-route result."""
    status = _manager().stop()
    print("Route stopped" if status.value == "stopped" else status.value.upper())


def main(argv: list[str] | None = None) -> int:
    """Parse and execute one CLI command with safe user-facing errors."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "list-sinks":
            list_sinks()
            return 0
        if args.command == "start":
            _cmd_start(args)
            return 0
        if args.command == "status":
            return _cmd_status()
        if args.command == "stop":
            _cmd_stop()
            return 0
    except (RouteLifecycleError, RouteSessionError, SessionStoreError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 1
