"""MetaOS CLI: remote sessions, nodes, resources, tray (temporary location)."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any

from ..stream.cli import (
    _load_target,
    bridge_stdio_socket,
    run_stdio_server,
    serve_tcp_session,
    serve_unix_session,
)
from ..stream.client import (
    RemoteViewer,
    spawn_ssh_transport,
    spawn_subprocess_transport,
    spawn_tcp_transport,
)


def run_app_remote(app: Any, spec: str) -> None:
    """Entry point used by ``App.run()`` when ``TEXTUAL_WGPU_REMOTE`` is set."""
    from .directory import record_python_executable
    from .media_hub import ensure_resource_service

    record_python_executable()
    if "ANDROID_ROOT" not in os.environ:
        ensure_resource_service()
    from ..stream.remote import run_stream_remote

    run_stream_remote(app, spec)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="textual-wgpu", description="Remote GPU UI runtime")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_stdio = sub.add_parser("serve-stdio", help="Run app over stdin/stdout binary protocol")
    s_stdio.add_argument("--app", default="textual_wgpu.demo:build_demo_app")
    s_stdio.add_argument("--width", type=int, default=1100)
    s_stdio.add_argument("--height", type=int, default=720)

    s_sock = sub.add_parser("serve", help="Run persistent session daemon on a UNIX socket")
    s_sock.add_argument("--socket", type=Path, required=True)
    s_sock.add_argument("--app", default="textual_wgpu.demo:build_demo_app")
    s_sock.add_argument("--width", type=int, default=1100)
    s_sock.add_argument("--height", type=int, default=720)

    s_att = sub.add_parser("attach", help="Attach local GPU window over SSH")
    s_att.add_argument("host", help="SSH host (e.g. user@workstation)")
    s_att.add_argument("remote_cmd", nargs=argparse.REMAINDER)

    s_loc = sub.add_parser("attach-local", help="Run local windowed client connected to a stdio server subprocess")
    s_loc.add_argument("--app", default="textual_wgpu.demo:build_demo_app")
    s_loc.add_argument("--width", type=int, default=1100)
    s_loc.add_argument("--height", type=int, default=720)

    s_conn = sub.add_parser("connect-socket", help="Bridge stdin/stdout to a UNIX session socket")
    s_conn.add_argument("--socket", type=Path, required=True)

    s_tcp = sub.add_parser("serve-tcp", help="Run persistent session daemon on a TCP port")
    s_tcp.add_argument("--host", default="127.0.0.1")
    s_tcp.add_argument("--port", type=int, default=7420)
    s_tcp.add_argument("--app", default="textual_wgpu.demo:build_demo_app")
    s_tcp.add_argument("--width", type=int, default=1100)
    s_tcp.add_argument("--height", type=int, default=720)
    s_tcp.add_argument("--no-advertise", action="store_true")

    s_atcp = sub.add_parser("attach-tcp", help="Attach local GPU window to a TCP session")
    s_atcp.add_argument("host", nargs="?", default="127.0.0.1")
    s_atcp.add_argument("port", nargs="?", type=int, default=7420)

    sub.add_parser("nodes", help="List saved Network OS nodes (Workstation, Phone, Cloud)")
    sub.add_parser("resources", help="List all independent device resources (cameras, mics, files)")
    s_tray = sub.add_parser("tray", help="Launch Ubuntu/GNOME top menu status panel")
    s_tray.add_argument("--install-autostart", action="store_true", help="Install Ubuntu autostart desktop entry")

    s_node = sub.add_parser("attach-node", help="Connect to a saved node by ID from nodes.json")
    s_node.add_argument("node_id", help="Node ID (e.g. workstation, phone, cloud)")
    return p


def _tcp_start_hooks() -> tuple[Any, Any]:
    from .directory import LanPresenceBeacon, record_python_executable
    from .media_hub import ensure_resource_service

    def _on_start() -> None:
        record_python_executable()
        if "ANDROID_ROOT" not in os.environ:
            ensure_resource_service()

    def _beacon(port: int) -> Any:
        return LanPresenceBeacon(
            app_title=str(os.environ.get("TEXTUAL_WGPU_TITLE", "textual-wgpu")),
            tcp_port=int(port),
        )

    return _on_start, _beacon


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "serve-stdio":
        app = _load_target(args.app)()
        asyncio.run(run_stdio_server(app, size=(args.width, args.height)))
        return 0
    if args.cmd == "serve":
        app = _load_target(args.app)()
        asyncio.run(serve_unix_session(app, args.socket, size=(args.width, args.height)))
        return 0
    if args.cmd == "serve-tcp":
        app = _load_target(args.app)()
        on_start, beacon = _tcp_start_hooks()
        asyncio.run(
            serve_tcp_session(
                app,
                host=args.host,
                port=args.port,
                size=(args.width, args.height),
                advertise=False if args.no_advertise else None,
                on_start=on_start,
                beacon_factory=beacon,
            ),
        )
        return 0
    if args.cmd == "attach-tcp":  # pragma: no cover
        viewer = RemoteViewer(connector=lambda: spawn_tcp_transport(args.host, args.port))
        viewer.run_windowed()
        return 0
    if args.cmd == "connect-socket":
        asyncio.run(bridge_stdio_socket(args.socket))
        return 0
    if args.cmd == "attach-local":  # pragma: no cover
        cmd = [
            sys.executable, "-m", "textual_wgpu.remote.cli",
            "serve-stdio", "--app", args.app,
            "--width", str(args.width), "--height", str(args.height),
        ]
        viewer = RemoteViewer(
            connector=lambda: spawn_subprocess_transport(cmd),
            size=(args.width, args.height),
        )
        viewer.run_windowed()
        return 0
    if args.cmd == "attach":  # pragma: no cover
        remote_cmd = [c for c in (args.remote_cmd or []) if c != "--"]
        if not remote_cmd:
            remote_cmd = ["python3", "-m", "textual_wgpu.remote.cli", "serve-stdio"]

        viewer = RemoteViewer(connector=lambda: spawn_ssh_transport(args.host, remote_cmd))
        viewer.run_windowed()
        return 0
    if args.cmd == "nodes":
        from .directory import NodeRegistry

        reg = NodeRegistry()
        for n in reg.list_nodes():
            print(f"{n.id:<14} [{n.role:<11}] {n.name:<24} {n.endpoint_label()}")
        return 0
    if args.cmd == "resources":
        from .directory import discover_all_resources

        for r in discover_all_resources():
            ep = f"{r.host}:{r.port}" if r.port else r.source
            print(f"{r.icon} {r.device_name:<20} [{r.kind:<6}] {r.label:<28} id={r.resource_id} ({ep})")
        return 0
    if args.cmd == "tray":
        from .tray import main as tray_main

        return tray_main(["--install-autostart"] if args.install_autostart else [])
    if args.cmd == "attach-node":  # pragma: no cover
        from .directory import NodeRegistry

        reg = NodeRegistry()
        node = reg.get(args.node_id)
        if node is None:
            print(f"Unknown node {args.node_id!r}. Run 'textual-wgpu nodes' to list saved nodes.", file=sys.stderr)
            return 2
        if node.transport == "tcp":
            viewer = RemoteViewer(connector=lambda: spawn_tcp_transport(node.host, node.port))
        elif node.transport == "local":
            cmd = [sys.executable, "-m", "textual_wgpu.remote.cli", "serve-stdio"]
            viewer = RemoteViewer(connector=lambda: spawn_subprocess_transport(cmd))
        else:
            target = f"{node.user}@{node.host}" if node.user else node.host
            viewer = RemoteViewer(connector=lambda: spawn_ssh_transport(target, [node.remote_cmd]))
        viewer.run_windowed()
        return 0
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
