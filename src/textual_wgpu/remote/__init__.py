"""Compatibility shim for the former ``textual_wgpu.remote`` package.

The remote-display layer lives in :mod:`textual_wgpu.stream`; the device mesh
lives in the separate ``metaos`` package.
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
from .directory import (
    AppEntry,
    DeviceProfile,
    NodeEntry,
    NodeRegistry,
    ResourceEntry,
    discover_all_resources,
    discover_local_apps,
    local_device_profile,
)

__all__ = [
    "AppEntry",
    "AsyncStreamTransport",
    "DeviceProfile",
    "DrawRecorder",
    "Frame",
    "FrameReassembler",
    "NodeEntry",
    "NodeRegistry",
    "Op",
    "Priority",
    "PriorityMux",
    "RemoteSceneState",
    "RemoteServerDriver",
    "RemoteViewer",
    "ResourceEntry",
    "StyleInterner",
    "apply_remote_frame",
    "discover_all_resources",
    "discover_local_apps",
    "local_device_profile",
    "replay_ops",
]
