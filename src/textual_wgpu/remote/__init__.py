"""Compatibility shim for the former ``textual_wgpu.remote`` package.

The remote-display primitives live in :mod:`textual_wgpu.drawops` (wire format
and scene recorder) and :mod:`textual_wgpu.stream` (transport, server driver,
viewer client). Device-mesh code lives in the separate ``metaos`` package.
"""

from __future__ import annotations

from ..drawops.protocol import Frame, Op, Priority
from ..drawops.recorder import (
    DrawRecorder,
    RemoteSceneState,
    StyleInterner,
    apply_remote_frame,
    replay_ops,
)
from ..stream import (
    AsyncStreamTransport,
    FrameReassembler,
    PriorityMux,
    RemoteServerDriver,
    RemoteViewer,
)

__all__ = [
    "AsyncStreamTransport",
    "DrawRecorder",
    "Frame",
    "FrameReassembler",
    "Op",
    "Priority",
    "PriorityMux",
    "RemoteSceneState",
    "RemoteServerDriver",
    "RemoteViewer",
    "StyleInterner",
    "apply_remote_frame",
    "replay_ops",
]
