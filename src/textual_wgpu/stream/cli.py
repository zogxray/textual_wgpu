"""Generic remote-display session host (stdio / UNIX socket / TCP).

No device-mesh knowledge: callers may pass ``on_start`` and ``beacon_factory``
to bring up their own presence/resource services.
"""

from __future__ import annotations

import asyncio
import importlib
import os
import sys
from pathlib import Path
from typing import Any, Callable

from .client import RemoteViewer, spawn_subprocess_transport, spawn_tcp_transport
from .server_driver import RemoteServerDriver
from .transport import AsyncStreamTransport


def _load_target(spec: str) -> Callable[[], Any]:
    """Resolve ``module:func`` (defaults to ``textual_wgpu.demo:build_demo_app``)."""
    mod_name, _, attr = spec.partition(":")
    if not attr:
        attr = "build_demo_app"
    mod = importlib.import_module(mod_name)
    fn = getattr(mod, attr)
    return fn


async def run_stdio_server(app: Any, *, size: tuple[int, int] = (1100, 720)) -> None:
    """Serve ``app`` over stdin/stdout binary transport."""
    raw_out = sys.stdout.buffer
    raw_in = sys.stdin.buffer
    # Guard binary stdout from stray print() calls in user apps.
    sys.stdout = sys.stderr
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: protocol, raw_in)
    w_transport, w_protocol = await loop.connect_write_pipe(
        asyncio.streams.FlowControlMixin,
        raw_out,
    )
    writer = asyncio.StreamWriter(w_transport, w_protocol, reader, loop)
    tx = AsyncStreamTransport(reader, writer)
    drv = RemoteServerDriver(app, tx, size=size)
    await drv.start()
    try:
        while drv.app._running:
            await asyncio.sleep(0.05)
    finally:
        await drv.stop()


async def _serve_stream_session(
    app: Any,
    drv_holder: list[RemoteServerDriver | None],
    active_lock: asyncio.Lock,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    *,
    size: tuple[int, int],
) -> None:
    prev_drv = drv_holder[0]
    if prev_drv is not None:
        # Preempt any stale/previous viewer so a newly connecting viewer attaches immediately.
        prev_drv.transport.close()
        if prev_drv._rx_task is not None and not prev_drv._rx_task.done():
            prev_drv._rx_task.cancel()

    async with active_lock:
        tx = AsyncStreamTransport(reader, writer)
        drv = drv_holder[0]
        if drv is None:
            drv = RemoteServerDriver(app, tx, size=size, detach_on_eof=True)
            drv_holder[0] = drv
            await drv.start()
            while drv.app._running and not tx._closed:
                await asyncio.sleep(0.02)
            scr = getattr(drv.app, "screen", None)
            if scr is not None and hasattr(scr, "on_screen_pause"):
                scr.on_screen_pause()
        else:
            if drv._rx_task is not None and not drv._rx_task.done():
                drv._rx_task.cancel()
                try:
                    await drv._rx_task
                except asyncio.CancelledError:
                    pass
            drv.transport.close()
            drv.transport = tx
            drv.recorder.reset_retained()
            await drv._send_hello()
            await drv.emit_frame()
            drv._rx_task = asyncio.create_task(drv._rx_loop())
            while drv.app._running and not tx._closed:
                await asyncio.sleep(0.02)
            scr = getattr(drv.app, "screen", None)
            if scr is not None and hasattr(scr, "on_screen_pause"):
                scr.on_screen_pause()


async def serve_unix_session(
    app: Any,
    socket_path: Path,
    *,
    size: tuple[int, int] = (1100, 720),
) -> None:
    """Keep ``app`` alive across client reconnects on a UNIX domain socket."""
    socket_path = socket_path.expanduser()
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    if socket_path.exists():
        socket_path.unlink()

    drv_holder: list[RemoteServerDriver | None] = [None]
    active_lock = asyncio.Lock()

    async def _handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await _serve_stream_session(app, drv_holder, active_lock, reader, writer, size=size)

    server = await asyncio.start_unix_server(_handle_client, path=str(socket_path))
    try:
        await server.serve_forever()
    finally:
        if drv_holder[0] is not None:
            await drv_holder[0].stop()
        server.close()


async def serve_tcp_session(
    app: Any,
    host: str = "127.0.0.1",
    port: int = 7420,
    *,
    size: tuple[int, int] = (1100, 720),
    advertise: bool | None = None,
    on_start: Callable[[], None] | None = None,
    beacon_factory: Callable[[int], Any] | None = None,
) -> None:
    """Keep ``app`` alive across client reconnects on a TCP port (default ``127.0.0.1:7420``)."""
    if callable(on_start):
        on_start()
    drv_holder: list[RemoteServerDriver | None] = [None]
    active_lock = asyncio.Lock()

    async def _handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await _serve_stream_session(app, drv_holder, active_lock, reader, writer, size=size)

    server = await asyncio.start_server(_handle_client, host=host, port=int(port))
    should_adv = (not os.environ.get("PYTEST_CURRENT_TEST")) if advertise is None else bool(advertise)
    beacon: Any = None
    if should_adv and callable(beacon_factory):
        beacon = beacon_factory(int(port))
        start = getattr(beacon, "start", None)
        if callable(start):
            start()
    try:
        await server.serve_forever()
    finally:
        if beacon is not None:
            stop = getattr(beacon, "stop", None)
            if callable(stop):
                stop()
        if drv_holder[0] is not None:
            await drv_holder[0].stop()
        server.close()


async def bridge_stdio_socket(socket_path: Path) -> None:
    """Forward stdin/stdout bytes ↔ a UNIX domain socket (no socat required)."""
    socket_path = socket_path.expanduser()
    if not socket_path.exists():
        print(
            f"Session socket not found: {socket_path}\n"
            f"Start the session first with:\n"
            f"  textual-wgpu serve --socket {socket_path} --app ...",
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(1)
    loop = asyncio.get_running_loop()
    s_reader, s_writer = await asyncio.open_unix_connection(str(socket_path))
    in_reader = asyncio.StreamReader()
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(in_reader), sys.stdin.buffer)
    w_tr, w_pr = await loop.connect_write_pipe(asyncio.streams.FlowControlMixin, sys.stdout.buffer)
    out_writer = asyncio.StreamWriter(w_tr, w_pr, in_reader, loop)

    async def _pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
        try:
            while chunk := await src.read(16384):
                dst.write(chunk)
                await dst.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                dst.close()
            except Exception:  # noqa: BLE001
                pass

    await asyncio.gather(_pump(in_reader, s_writer), _pump(s_reader, out_writer))


def attach_tcp(host: str = "127.0.0.1", port: int = 7420, *, size: tuple[int, int] = (1100, 720)) -> None:
    """Open a local GPU window attached to a TCP session."""
    viewer = RemoteViewer(connector=lambda: spawn_tcp_transport(host, port), size=size)
    viewer.run_windowed()


def attach_subprocess(app_spec: str = "textual_wgpu.demo:build_demo_app", *, size: tuple[int, int] = (1100, 720)) -> None:
    """Run a local windowed viewer attached to a stdio server subprocess."""
    cmd = [
        sys.executable, "-m", "textual_wgpu.stream.cli",
        "serve-stdio", "--app", app_spec,
        "--width", str(size[0]), "--height", str(size[1]),
    ]
    viewer = RemoteViewer(connector=lambda: spawn_subprocess_transport(cmd), size=size)
    viewer.run_windowed()


def build_parser() -> "argparse.ArgumentParser":
    import argparse

    p = argparse.ArgumentParser(prog="textual-wgpu", description="Remote GPU UI session host (library core)")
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

    s_conn = sub.add_parser("connect-socket", help="Bridge stdin/stdout to a UNIX session socket")
    s_conn.add_argument("--socket", type=Path, required=True)

    s_loc = sub.add_parser("attach-local", help="Run local windowed client connected to a stdio server subprocess")
    s_loc.add_argument("--app", default="textual_wgpu.demo:build_demo_app")
    s_loc.add_argument("--width", type=int, default=1100)
    s_loc.add_argument("--height", type=int, default=720)
    return p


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
        asyncio.run(
            serve_tcp_session(
                app,
                host=args.host,
                port=args.port,
                size=(args.width, args.height),
                advertise=False if args.no_advertise else None,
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
            sys.executable, "-m", "textual_wgpu.stream.cli",
            "serve-stdio", "--app", args.app,
            "--width", str(args.width), "--height", str(args.height),
        ]
        viewer = RemoteViewer(
            connector=lambda: spawn_subprocess_transport(cmd),
            size=(args.width, args.height),
        )
        viewer.run_windowed()
        return 0
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
