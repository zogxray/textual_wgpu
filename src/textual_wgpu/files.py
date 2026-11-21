"""File-source providers for the in-app picker.

The library ships :class:`LocalFileProvider`; applications can register more
(e.g. a remote device provider) without the core runtime importing them.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class FileItem:
    """One row in a provider listing.

    ``action`` is one of ``"dir"``, ``"file"``, ``"up"``, ``"info"``.
    """

    action: str
    path: str
    label: str


@runtime_checkable
class FileProvider(Protocol):
    id: str
    kind: str
    icon: str
    label: str
    is_local: bool

    def roots(self) -> list[FileItem]: ...

    def listdir(self, path: str) -> list[FileItem]: ...

    def read(self, path: str) -> tuple[str, bytes] | None: ...


class LocalFileProvider:
    """This machine's home / Downloads."""

    id = "local"
    kind = "local"
    icon = "💻"
    label = "This device"
    is_local = True

    def __init__(self, *, name: str | None = None) -> None:
        self.label = name or (socket.gethostname() or "This device")

    def roots(self) -> list[FileItem]:
        out: list[FileItem] = []
        downloads = Path.home() / "Downloads"
        if downloads.is_dir():
            out.append(FileItem("dir", str(downloads), f"{self.icon} {self.label} · Downloads/"))
        out.append(FileItem("dir", str(Path.home()), f"{self.icon} {self.label} · Home/"))
        return out

    def listdir(self, path: str) -> list[FileItem]:
        folder = Path(path or "~").expanduser()
        out: list[FileItem] = []
        if folder.parent != folder:
            out.append(FileItem("up", str(folder.parent), "↑ ..  (Back)"))
        try:
            kids = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            kids = []
        for kid in kids:
            if kid.name.startswith("."):
                continue
            if kid.is_dir():
                out.append(FileItem("dir", str(kid), f"▸ {kid.name}/"))
            else:
                out.append(FileItem("file", str(kid), f"  {kid.name}"))
        return out

    def read(self, path: str) -> tuple[str, bytes] | None:
        p = Path(path).expanduser()
        try:
            return p.name, p.read_bytes()
        except OSError:
            return None


def provider_value(provider: Any, path: str) -> Any:
    """Value handed to the picker callback for a provider path."""
    if getattr(provider, "is_local", False):
        return Path(path).expanduser().resolve()
    return path
