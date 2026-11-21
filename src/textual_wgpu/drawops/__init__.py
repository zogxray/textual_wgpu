"""Binary draw-op protocol and scene recorder (rendering primitives, no I/O)."""

from __future__ import annotations

from .protocol import Frame, Op, Priority
from .recorder import DrawRecorder, RemoteSceneState, StyleInterner, apply_remote_frame, replay_ops

__all__ = [
    "DrawRecorder",
    "Frame",
    "Op",
    "Priority",
    "RemoteSceneState",
    "StyleInterner",
    "apply_remote_frame",
    "replay_ops",
]
