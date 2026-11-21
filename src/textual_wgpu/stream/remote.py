"""``TEXTUAL_WGPU_REMOTE`` entry: serve an app over a binary stream."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any


def run_stream_remote(app: Any, spec: str) -> None:
    """Serve ``app`` over stdio / LAN TCP / UNIX socket / TCP per ``spec``."""
    from .cli import run_stdio_server, serve_tcp_session, serve_unix_session

    s = (spec or "").strip()
    size = tuple(getattr(app, "SIZE", (1100, 720)))
    if s in ("stdio", "1", "true"):
        asyncio.run(run_stdio_server(app, size=size))
        return
    if s == "lan":
        asyncio.run(serve_tcp_session(app, host="127.0.0.1", port=7420, size=size))
        return
    if s.startswith("unix:"):
        sock = Path(s[5:]).expanduser()
        asyncio.run(serve_unix_session(app, sock, size=size))
        return
    if s.startswith("tcp:"):
        hp = s[4:]
        host, _, port_s = hp.rpartition(":")
        host = host or "127.0.0.1"
        port = int(port_s) if port_s.isdigit() else 7420
        asyncio.run(serve_tcp_session(app, host=host, port=port, size=size))
        return
    raise ValueError(
        f"Unsupported TEXTUAL_WGPU_REMOTE={spec!r} "
        "(expected 'stdio', 'lan', 'unix:<path>', or 'tcp:<host>:<port>')"
    )


class RemoteDriver:
    """Blocking pseudo-driver that serves ``app`` instead of opening a window."""

    def __init__(self, app: Any, spec: str) -> None:
        self.app = app
        self.spec = spec

    def run_blocking(self) -> None:
        run_stream_remote(self.app, self.spec)
