"""Viewport3D + Video planes: Client/Server GPU balancing, parallel render, and remote loopback (library core).

Mesh-specific tests (camera/mic/speaker/clipboard/AI/sessions/media screen file
loading) live in ``metaos/tests/test_planes_3d_and_media.py``.
"""

from __future__ import annotations

import asyncio

from PIL import Image, ImageDraw

from textual_wgpu.drawops.protocol import encode_caps
from textual_wgpu.geometry import Rect
from textual_wgpu.mode_app import ModeApp
from textual_wgpu.stream import (
    AsyncStreamTransport,
    Frame,
    Op,
    Priority,
    RemoteServerDriver,
    RemoteViewer,
)
from textual_wgpu.screen import Screen
from textual_wgpu.theme import Theme
from textual_wgpu.widgets import Horizontal, Panel, TextArea, Video, Viewport3D
from textual_wgpu.widgets.viewport3d import ClientCapabilities


def _make_pipe_pair():
    loop = asyncio.get_running_loop()
    s2c_r = asyncio.StreamReader(loop=loop)
    c2s_r = asyncio.StreamReader(loop=loop)

    class _Pipe(asyncio.Transport):
        def __init__(self, target: asyncio.StreamReader) -> None:
            super().__init__()
            self._target = target
            self._closed = False

        def write(self, data) -> None:
            if not self._closed:
                self._target.feed_data(bytes(data))

        def is_closing(self) -> bool:
            return self._closed

        def close(self) -> None:
            if not self._closed:
                self._closed = True
                self._target.feed_eof()

    s2c_w = asyncio.StreamWriter(_Pipe(s2c_r), asyncio.StreamReaderProtocol(s2c_r, loop=loop), s2c_r, loop)
    c2s_w = asyncio.StreamWriter(_Pipe(c2s_r), asyncio.StreamReaderProtocol(c2s_r, loop=loop), c2s_r, loop)
    return s2c_r, s2c_w, c2s_r, c2s_w


def test_viewport3d_gpu_balancing_policy():
    small = Viewport3D(scene_vram_bytes=8 * 1024 * 1024)
    huge = Viewport3D(scene_vram_bytes=2 * 1024 * 1024 * 1024)
    private = Viewport3D(scene_vram_bytes=1024, allow_client_assets=False)

    strong_client = ClientCapabilities(has_gpu=True, vram_mb=2048)
    thin_client = ClientCapabilities(has_gpu=False, vram_mb=0)

    assert small.choose_execution_mode(strong_client) == "client"
    assert huge.choose_execution_mode(strong_client) == "server"
    assert private.choose_execution_mode(strong_client) == "server"
    assert small.choose_execution_mode(thin_client) == "server"


def test_viewport3d_and_video_local_paint():
    class Body(Screen):
        DEFAULT_CSS = "#main { height: 1fr; } #vp { width: 1fr; } #vid { width: 1fr; }"

        def compose(self):
            vp = Viewport3D(id="vp")
            vid = Video(id="vid")
            vid.push_rgba_frame(16, 16, b"\x20\xd0\x50\xff" * (16 * 16))
            yield Horizontal(vp, vid, id="main")

    app = ModeApp([("m", "M", Body)], theme=Theme.system(), start="m")
    app._pixel_size = (640, 320)
    screen = app._ensure_screen()
    screen.layout(Rect(0, 0, 640, 320))
    img = Image.new("RGBA", (640, 320))
    screen.paint(ImageDraw.Draw(img))
    # Video green pixels painted on right half; 3D shaded mesh painted on left half
    assert img.getpixel((480, 160))[:3] == (0x20, 0xD0, 0x50)
    vp = screen.query_one("#vp", Viewport3D)
    prev_yaw = vp.yaw
    assert vp.on_key("right") is True
    assert vp.yaw > prev_yaw


async def test_remote_3d_client_mode_vs_server_mode_and_video_passthrough():
    class Body(Screen):
        DEFAULT_CSS = "#main { height: 1fr; } #vp { width: 1fr; } #chat { width: 32; }"

        def compose(self):
            vp = Viewport3D(id="vp", scene_vram_bytes=2 * 1024 * 1024)
            vid = Video(id="vid")
            chat = TextArea("hello", id="chat")
            yield Horizontal(Panel(vp, title="3D"), vid, Panel(chat, title="CHAT"), id="main")

    s2c_r, s2c_w, c2s_r, c2s_w = _make_pipe_pair()
    server_tx = AsyncStreamTransport(c2s_r, s2c_w)
    client_tx = AsyncStreamTransport(s2c_r, c2s_w)
    app = ModeApp([("m", "M", Body)], theme=Theme.system(), start="m")
    drv = RemoteServerDriver(app, server_tx, size=(800, 400))
    viewer = RemoteViewer(client_tx, size=(800, 400))

    async def _drain_until(op_target: int, *, surf_id: int | None = None) -> list[Frame]:
        seen: list[Frame] = []
        while True:
            f = await asyncio.wait_for(viewer.transport.recv(), timeout=2.0)
            assert f is not None
            viewer.handle_frame(f)
            seen.append(f)
            if f.op == op_target and (surf_id is None or f.surf_id == surf_id):
                return seen

    await drv.start()
    try:
        # Initial connect defaults to client-GPU 3D mode (64B uniform BUF_WRITE!)
        init_frames = await _drain_until(Op.FRAME_COMMIT)
        assert any(f.op == Op.PLANE_RECT for f in init_frames)
        assert any(f.op == Op.BUF_WRITE for f in init_frames)
        img_client = viewer.render_image()
        assert img_client.size == (800, 400)
        vp = app.screen.query_one("#vp", Viewport3D)
        cx, cy = (vp.rect.x + vp.rect.x1) // 2, (vp.rect.y + vp.rect.y1) // 2
        # Verify OP_CLEAR_RECT punched through Panel so 3D mesh pixels are visible (not panel bg)
        assert img_client.getpixel((cx, cy)) != app.theme.rgba("panel")

        # Now client reports thin GPU (has_gpu=False) -> server switches 3D to server-rendered VID_NALU!
        await viewer.transport.send_now(
            Frame(op=Op.CAPS, payload=encode_caps(has_gpu=False, vram_mb=0), prio=Priority.P0_CONTROL),
        )
        srv_frames = await _drain_until(Op.VID_NALU)
        assert any(f.op == Op.VID_NALU for f in srv_frames)

        # Queue a compressed Video passthrough NALU packet + verify P2 delivery
        vid = app.screen.query_one("#vid", Video)
        vid.push_packet(12345, b"\x00\x00\x00\x01\x65FAKE_H264_IDR", keyframe=True)
        await drv.emit_frame()
        await _drain_until(Op.VID_NALU, surf_id=vid.surf_id)
        assert viewer.state.planes[vid.surf_id]["last_nalu"] == b"\x00\x00\x00\x01\x65FAKE_H264_IDR"

        # Push an RGBA Video frame smaller than Video.rect (raw fast-path when prefer_hw_video=False)
        drv.prefer_hw_video = False
        vid.push_rgba_frame(64, 32, b"\x20\xd0\x60\xff" * (64 * 32))
        await drv.emit_frame()
        await _drain_until(Op.VID_NALU, surf_id=vid.surf_id)
        img_vid = viewer.render_image()
        vx, vy = (vid.rect.x + vid.rect.x1) // 2, (vid.rect.y + vid.rect.y1) // 2
        assert img_vid.getpixel((vx, vy))[:3] == (0x20, 0xD0, 0x60)

        # HEVC/H.264 StreamVideoEncoder -> VID_NALU -> StreamVideoDecoder round-trip lives in
        # metaos/tests/test_planes_3d_and_media.py (depends on metaos.mesh.media_codec).
    finally:
        await drv.stop()
        viewer.transport.close()
