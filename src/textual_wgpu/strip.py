"""Strip — one painted line of styled segments (Textual Strip analogue).

The cell compositor (``compositor.paint_strips``) is the preferred paint path:
widgets emit ``list[Strip]``; the compositor maps them onto a mono cell grid.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL import ImageDraw

RGBA = tuple[int, int, int, int]

# Braille dot positions within a 2×4 grid (columns 0-1, rows 0-3).
# Bit layout: dots 1-8 → columns [0,0,0,1,1,1,1,1] rows [0,1,2,0,1,2,3,3]
# (Unicode Braille Patterns, U+2800–U+28FF).
_BRAILLE_LO = 0x2800
_BRAILLE_HI = 0x28FF
_BRAILLE_DOT_POS: list[tuple[int, int]] = [
    (0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (0, 3), (1, 3),
]


def _is_braille(ch: str) -> bool:
    if len(ch) != 1:
        return False
    o = ord(ch)
    return _BRAILLE_LO <= o <= _BRAILLE_HI


def _paint_braille(
    draw: "ImageDraw.ImageDraw | object",
    x: int,
    y: int,
    cell_w: int,
    cell_h: int,
    text: str,
    fill: RGBA,
) -> None:
    """Render Braille dots as 2×2 filled rectangles (no font dependency).

    Works identically on PIL ``ImageDraw`` and the GPU ``DrawRecorder`` —
    both support ``rectangle(xy, fill=...)``. Each Braille cell is a 2-col
    × 4-row grid of dots; we draw a small filled square per active bit.
    """
    # Dot size: ~40% of the sub-cell, min 2px so dots are visible at any size.
    dot_w = max(2, cell_w // 2 - 1)
    dot_h = max(2, cell_h // 4 - 1)
    # Sub-cell grid: 2 columns × 4 rows within each braille cell.
    sub_w = cell_w / 2.0
    sub_h = cell_h / 4.0
    for i, ch in enumerate(text):
        if not _is_braille(ch):
            continue
        code = ord(ch) - _BRAILLE_LO
        cx0 = x + i * cell_w
        for bit in range(8):
            if code & (1 << bit):
                col, row = _BRAILLE_DOT_POS[bit]
                dx = int(cx0 + col * sub_w + (sub_w - dot_w) / 2)
                dy = int(y + row * sub_h + (sub_h - dot_h) / 2)
                draw.rectangle(
                    [dx, dy, dx + dot_w - 1, dy + dot_h - 1],
                    fill=fill,
                )


@dataclass
class Segment:
    """Text run with optional foreground / background RGBA + emphasis."""

    text: str
    style: RGBA | None = None  # foreground; None → theme default
    bgcolor: RGBA | None = None
    bold: bool = False
    italic: bool = False
    underline: bool = False
    meta: dict | None = None  # e.g. click actions from Rich


@dataclass
class Strip:
    """A single row of segments. Sole content unit for the cell compositor."""

    segments: list[Segment] = field(default_factory=list)

    @classmethod
    def from_text(
        cls,
        text: str,
        style: RGBA | None = None,
        *,
        bgcolor: RGBA | None = None,
    ) -> Strip:
        return cls([Segment(text, style, bgcolor)])

    @classmethod
    def blank(cls, width: int = 0, *, bgcolor: RGBA | None = None) -> Strip:
        if width <= 0:
            return cls([])
        return cls([Segment(" " * width, bgcolor=bgcolor)])

    def __len__(self) -> int:
        return sum(len(s.text) for s in self.segments)

    def plain(self) -> str:
        return "".join(s.text for s in self.segments)

    def join(self, other: Strip) -> Strip:
        return Strip(list(self.segments) + list(other.segments))

    def __add__(self, other: object) -> Strip:
        if isinstance(other, Strip):
            return self.join(other)
        if isinstance(other, Segment):
            return Strip(list(self.segments) + [other])
        if isinstance(other, str):
            return self.join(Strip.from_text(other))
        return NotImplemented

    def crop(self, start: int, end: int | None = None) -> Strip:
        """Slice by character columns (Textual ``Strip.crop`` analogue)."""
        plain = self.plain()
        if end is None:
            end = len(plain)
        start = max(0, start)
        end = max(start, min(len(plain), end))
        if start == 0 and end == len(plain):
            return Strip(list(self.segments))
        out: list[Segment] = []
        pos = 0
        for seg in self.segments:
            seg_end = pos + len(seg.text)
            if seg_end <= start:
                pos = seg_end
                continue
            if pos >= end:
                break
            lo = max(0, start - pos)
            hi = min(len(seg.text), end - pos)
            if lo < hi:
                out.append(Segment(
                    seg.text[lo:hi], seg.style, seg.bgcolor,
                    bold=seg.bold, italic=seg.italic,
                    underline=seg.underline, meta=seg.meta,
                ))
            pos = seg_end
        return Strip(out)

    def paint(
        self,
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        *,
        font,
        default_fill: RGBA,
        max_chars: int | None = None,
    ) -> int:
        """Draw left→right (proportional advance). Return characters rendered."""
        shown = 0
        cx = x
        for seg in self.segments:
            text = seg.text
            if max_chars is not None:
                remain = max_chars - shown
                if remain <= 0:
                    break
                text = text[:remain]
            if not text:
                continue
            fill = seg.style if seg.style is not None else default_fill
            draw.text((cx, y), text, font=font, fill=fill)
            try:
                cx += int(round(font.getlength(text)))
            except Exception:  # noqa: BLE001
                cx += len(text) * 8
            shown += len(text)
        return shown

    def paint_cells(
        self,
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        *,
        cell_w: int,
        cell_h: int,
        font,
        default_fg: RGBA,
        default_bg: RGBA | None = None,
        max_cells: int | None = None,
        font_size: int | None = None,
    ) -> int:
        """Draw on a fixed mono cell grid (bg fills + glyphs). Return cells used."""
        from .fonts import mono

        shown = 0
        cx = x
        size = font_size
        if size is None:
            size = getattr(font, "size", None) or 13
        size_i = int(size)
        for seg in self.segments:
            text = seg.text
            if max_cells is not None:
                remain = max_cells - shown
                if remain <= 0:
                    break
                text = text[:remain]
            if not text:
                continue
            n = len(text)
            bg = seg.bgcolor if seg.bgcolor is not None else default_bg
            if bg is not None:
                draw.rectangle(
                    [cx, y, cx + n * cell_w - 1, y + cell_h - 1],
                    fill=bg,
                )
            fill = seg.style if seg.style is not None else default_fg
            if seg.bold or seg.italic:
                f = mono(size_i, bold=seg.bold, italic=seg.italic)
            else:
                f = font
            # Vertically center glyphs in the cell (avoids “stuck to top” chrome).
            descent = 2
            try:
                ascent, descent = f.getmetrics()
                text_h = max(1, int(ascent) + int(descent))
                descent = int(descent)
            except Exception:  # noqa: BLE001
                text_h = max(1, size_i)
            ty = y + max(0, (cell_h - text_h) // 2)
            # Braille: render dots as filled rectangles, not font glyphs.
            # ab_glyph (native GPU) has no fontconfig fallback → font_mono's
            # missing Braille renders as tofu squares. PIL does fall back
            # but the fallback is sparse at small sizes. Rendering 2x2 dots
            # directly works identically in both PIL and GPU paths.
            if any(_is_braille(ch) for ch in text):
                _paint_braille(draw, cx, y, cell_w, cell_h, text, fill)
            else:
                draw.text((cx, ty), text, font=f, fill=fill)
            if seg.underline:
                uy = ty + text_h - max(1, descent)
                draw.line(
                    [(cx, uy), (cx + n * cell_w - 1, uy)],
                    fill=fill, width=1,
                )
            cx += n * cell_w
            shown += n
        return shown
