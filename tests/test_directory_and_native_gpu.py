"""Library tests: binary app/launch protocol codecs and tw_native GPU rendering.

Mesh tests (NodeRegistry, app discovery, hot-swap, LAN beacon) live in
``metaos/tests/test_directory_mesh.py``.
"""

from __future__ import annotations

from pathlib import Path

from textual_wgpu.drawops.recorder import DrawRecorder
from textual_wgpu.drawops.protocol import (
    decode_app_list,
    decode_launch_app,
    decode_launch_status,
    encode_app_list,
    encode_launch_app,
    encode_launch_status,
)
from textual_wgpu.geometry import Rect


def test_app_directory_protocol_codecs():
    apps = [
        ("demo", "Demo", "Full suite", "python"),
        ("demo:media", "Media", "Video & audio", "mode"),
    ]
    raw = encode_app_list(apps)
    assert decode_app_list(raw) == apps

    la = encode_launch_app("demo:media", "--hd")
    assert decode_launch_app(la) == ("demo:media", "--hd")

    ls = encode_launch_status(True, "demo:media", "Switched")
    assert decode_launch_status(ls) == (True, "demo:media", "Switched")


def test_tw_native_gpu_compiler_and_optional_offscreen_render():
    from textual_wgpu.blit import GpuDrawOpRenderer, load_tw_native
    from textual_wgpu.demo import build_demo_app

    nat = load_tw_native()
    if nat is None:
        return

    comp = nat.GpuUiCompiler()
    rec = DrawRecorder(raw_blob_mode=True, measure_fn=comp.measure_text)
    app = build_demo_app()
    scr = app._ensure_screen()
    scr.layout(Rect(0, 0, 800, 500))
    rec.begin_frame()
    rec.begin_layer("root", (0, 0, 800, 500))
    scr.paint(rec)
    rec.end_layer()
    rec.finish_frame()

    comp.set_styles(rec.styles.drain_new())
    inst_bytes, batches, uploads = comp.compile_layers(800, 500, rec._frame_raw_layers)
    assert len(inst_bytes) > 0 and len(inst_bytes) % 64 == 0
    assert len(batches) >= 1
    assert len(uploads) >= 1

    # Second identical frame produces zero new glyph atlas uploads
    _i2, _b2, uploads2 = comp.compile_layers(800, 500, rec._frame_raw_layers)
    assert uploads2 == []

    # Verify native 3D mesh acceleration
    mesh = nat.render_mesh_rgba(64, 48, 0.5, 0.3, 1.0, (20, 20, 24, 255), (108, 178, 235))
    assert len(mesh) == 64 * 48 * 4

    # Verify real headless wgpu GPU render when an adapter is available
    import wgpu

    adapter = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
    if adapter is not None:
        device = adapter.request_device_sync()
        tex = device.create_texture(
            size=(800, 500, 1),
            format="rgba8unorm",
            usage=wgpu.TextureUsage.RENDER_ATTACHMENT | wgpu.TextureUsage.COPY_SRC,
        )
        renderer = GpuDrawOpRenderer(device, "rgba8unorm", native_mod=nat)
        renderer.render_frame(tex.create_view(), 800, 500, app.theme.rgba("background"), rec)
        raw = device.queue.read_texture(
            {"texture": tex}, {"bytes_per_row": 800 * 4, "rows_per_image": 500}, (800, 500, 1),
        )
        assert len(raw) == 800 * 500 * 4
        assert len(set(bytes(raw[: 800 * 40 * 4]))) > 8
