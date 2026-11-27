"""App/system theme tokens — Textual Theme parity + system palette."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _hex_to_rgba(value: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = (value or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (0, 0, 0, alpha)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def _resolve_color_str(raw: str, background_hex: str, alpha: int = 255) -> tuple[int, int, int, int]:
    """Resolve a CSS color string to RGBA, handling ``auto N%`` and ``hex N%``.

    Textual's ColorSystem generates values like ``"auto 60%"`` (foreground
    at 60% luminosity against background) and ``"#D4AD72 35%"`` (hex with
    alpha). This function resolves them to concrete RGBA tuples.
    """
    s = (raw or "").strip()
    if not s:
        return (0, 0, 0, alpha)

    # "auto N%" → foreground at N% of full opacity over background
    if s.startswith("auto"):
        parts = s.split()
        pct = 100.0
        if len(parts) > 1 and parts[1].endswith("%"):
            try:
                pct = float(parts[1].rstrip("%"))
            except ValueError:
                pass
        # "auto" = white or black for max contrast, then at pct% alpha
        bg = _hex_to_rgba(background_hex)
        # Determine contrast color (white for dark bg, black for light bg)
        lum = (bg[0] * 0.299 + bg[1] * 0.587 + bg[2] * 0.114) / 255
        fg = (255, 255, 255) if lum < 0.5 else (0, 0, 0)
        a = max(0, min(255, int(pct / 100 * 255)))
        return (fg[0], fg[1], fg[2], a)

    # "#RRGGBB N%" → hex with alpha percentage
    parts = s.split()
    hex_part = parts[0]
    pct = 100.0
    if len(parts) > 1 and parts[1].endswith("%"):
        try:
            pct = float(parts[1].rstrip("%"))
        except ValueError:
            pass
    rgba = _hex_to_rgba(hex_part)
    a = max(0, min(255, int(pct / 100 * 255))) if pct < 100 else alpha
    return (rgba[0], rgba[1], rgba[2], a)


def _prefer_dark() -> bool:
    """Best-effort host preference (terminal / desktop). Default: dark."""
    forced = (os.environ.get("TEXTUAL_WGPU_THEME") or "").strip().lower()
    if forced in ("dark", "light"):
        return forced == "dark"
    cfg = os.environ.get("COLORFGBG") or ""
    if ";" in cfg:
        try:
            bg = int(cfg.split(";")[-1])
            if bg in (7, 15):
                return False
            if bg in (0, 8):
                return True
        except ValueError:
            pass
    gtk = (os.environ.get("GTK_THEME") or "").lower()
    if "dark" in gtk:
        return True
    if "light" in gtk:
        return False
    return True


def _blend_hex(a: str, b: str, t: float = 0.5) -> str:
    ra, ga, ba, _ = _hex_to_rgba(a)
    rb, gb, bb, _ = _hex_to_rgba(b)
    return "#{:02X}{:02X}{:02X}".format(
        int(ra + (rb - ra) * t),
        int(ga + (gb - ga) * t),
        int(ba + (bb - ba) * t),
    )


@dataclass(frozen=True)
class Theme:
    """Semantic colors compatible with Textual ``Theme(...)`` + wgpu tokens."""

    name: str = "textual-wgpu"
    primary: str = "#5A5A5A"
    secondary: str | None = None
    warning: str | None = None
    error: str | None = None
    success: str | None = None
    accent: str = "#6CB2EB"
    foreground: str = "#E8E8E8"
    background: str = "#1A1A1A"
    surface: str = "#242424"
    panel: str = "#2E2E2E"
    boost: str = "#3A3A3A"
    muted: str = ""
    dark: bool = True
    luminosity_spread: float = 0.15
    text_alpha: float = 0.95
    variables: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.muted:
            object.__setattr__(
                self, "muted", _blend_hex(self.foreground, self.background, 0.45),
            )
        if self.secondary is None:
            object.__setattr__(self, "secondary", self.primary)
        if self.warning is None:
            object.__setattr__(self, "warning", "#D4AD72")
        if self.error is None:
            object.__setattr__(self, "error", "#B04A4A")
        if self.success is None:
            object.__setattr__(self, "success", "#4E9A66")
        # Generate the full design-system palette (Textual ColorSystem parity).
        # This produces 80+ tokens: text-muted (auto 60%), accent-darken-1,
        # primary-lighten-2, boost, border, scrollbar, etc. — all resolved
        # from the theme seeds. Without this, the library's chrome widgets
        # get a static gray "muted" instead of the brand-appropriate value.
        object.__setattr__(self, "_generated", self._generate_palette())

    def _generate_palette(self) -> dict[str, str]:
        """Generate the full design-system variable palette.

        Uses Textual's ``ColorSystem.generate()`` when available (the
        ``[parity]`` extra), producing the same 80+ tokens that Textual's
        CSS resolver sees. Falls back to a minimal flat map otherwise.
        """
        try:
            from textual.design import ColorSystem

            cs = ColorSystem(
                primary=self.primary,
                secondary=self.secondary,
                warning=self.warning,
                error=self.error,
                success=self.success,
                accent=self.accent,
                foreground=self.foreground,
                background=self.background,
                surface=self.surface,
                panel=self.panel,
                boost=self.boost,
                dark=self.dark,
                luminosity_spread=self.luminosity_spread,
                text_alpha=self.text_alpha,
                variables=self.variables,
            )
            palette = cs.generate()
            # Apply the theme's own variable overrides on top.
            palette.update(self.variables)
            return palette
        except Exception:  # noqa: BLE001 — Textual not installed
            # Minimal fallback: just the flat theme fields.
            out: dict[str, str] = {}
            for attr in ("primary", "secondary", "warning", "error", "success",
                         "accent", "foreground", "background", "surface",
                         "panel", "boost", "muted"):
                val = getattr(self, attr, None)
                if val:
                    out[attr] = val
            out["text"] = self.foreground
            out["text-muted"] = self.muted
            out["border"] = self.primary
            out.update(self.variables)
            return out

    def rgba(self, key: str, alpha: int = 255) -> tuple[int, int, int, int]:
        """Resolve a color key to RGBA.

        Supports all Textual design-system tokens (``text-muted``,
        ``accent-darken-1``, ``primary-lighten-2``, ``border``, …) via
        the generated palette. Resolves ``auto N%`` formulas against the
        background color.
        """
        # 1) Direct theme field — takes priority for fields the app set
        #    explicitly (primary, accent, boost, panel, …).
        #    Exception: "muted" — the flat field is auto-derived as gray,
        #    but the generated "text-muted" (auto 60%) is the proper value
        #    that matches Textual's design system.
        if key != "muted":
            val = getattr(self, key, None)
            if isinstance(val, str) and val:
                return _hex_to_rgba(val, alpha)
        # 2) Generated palette — for design-system tokens not in the flat
        #    fields (text-muted, accent-darken-1, border, scrollbar, …).
        gen = self.__dict__.get("_generated")
        if gen is None:
            gen = self._generate_palette()
            object.__setattr__(self, "_generated", gen)
        # "muted" → prefer generated "text-muted" (auto 60%) over flat field
        lookup = key
        if key == "muted":
            lookup = "text-muted"
        raw = gen.get(lookup)
        if raw is not None:
            return _resolve_color_str(raw, self.background, alpha)
        # 3) Theme variables dict
        if key in self.variables:
            return _resolve_color_str(self.variables[key], self.background, alpha)
        return _hex_to_rgba(self.foreground, alpha)

    def clear_rgba_f(self) -> tuple[float, float, float, float]:
        r, g, b, a = self.rgba("background")
        return (r / 255, g / 255, b / 255, a / 255)

    @classmethod
    def system(cls) -> Theme:
        """Neutral palette derived from host light/dark preference."""
        if _prefer_dark():
            return cls(
                name="system-dark",
                background="#1A1A1A",
                surface="#242424",
                panel="#2E2E2E",
                boost="#3A3A3A",
                foreground="#E8E8E8",
                muted="#9A9A9A",
                accent="#6CB2EB",
                primary="#5A5A5A",
                dark=True,
            )
        return cls(
            name="system-light",
            background="#F5F5F5",
            surface="#FFFFFF",
            panel="#EBEBEB",
            boost="#E0E0E0",
            foreground="#1A1A1A",
            muted="#6A6A6A",
            accent="#0B57D0",
            primary="#C8C8C8",
            dark=False,
        )

    @classmethod
    def from_mapping(cls, data: dict[str, str], *, name: str = "custom") -> Theme:
        """Build from an application-provided token map."""
        base = cls.system()
        return cls(
            name=name,
            background=data.get("background") or data.get("bg") or base.background,
            surface=data.get("surface") or base.surface,
            panel=data.get("panel") or base.panel,
            boost=data.get("boost") or base.boost,
            foreground=data.get("foreground") or data.get("ink") or base.foreground,
            muted=data.get("muted") or base.muted,
            accent=data.get("accent") or data.get("hi") or base.accent,
            primary=data.get("primary") or base.primary,
        )


BUILTIN_THEMES: dict[str, Theme] = {
    "textual-dark": Theme(
        name="textual-dark",
        primary="#0178D4",
        secondary="#004578",
        accent="#FFA62B",
        foreground="#E0E0E0",
        background="#121212",
        surface="#1E1E1E",
        panel="#262626",
        boost="#2E2E2E",
        muted="#8A8A8A",
        dark=True,
    ),
    "textual-light": Theme(
        name="textual-light",
        primary="#004578",
        secondary="#0178D4",
        accent="#0178D4",
        foreground="#1A1A1A",
        background="#F2F2F2",
        surface="#FFFFFF",
        panel="#E5E5E5",
        boost="#D8D8D8",
        muted="#6A6A6A",
        dark=False,
    ),
}
