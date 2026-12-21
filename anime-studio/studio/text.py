"""Multilingual text engine.

Renders words as individual sprites so captions can animate word by word in
any script: Arabic (true RTL shaping via raqm), CJK, Latin, mixed lines such
as "Bistro POS" inside an Arabic sentence. Each word gets the right font, and
lines are laid out with a small word-level bidi algorithm.

Markup: wrap words in [brackets] or *asterisks* to highlight them.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_DIRS = ["/usr/share/fonts", str(Path(__file__).resolve().parent.parent / "assets" / "fonts")]

FONT_FILES = {
    "arabic": ["NotoSansArabic-Bold.ttf", "NotoKufiArabic-Bold.ttf", "NotoNaskhArabic-Bold.ttf"],
    "arabic_display": ["NotoSansArabic-Bold.ttf", "NotoKufiArabic-Bold.ttf"],  # Kufi lacks . ! glyphs
    "cjk": ["NotoSansCJK-Black.ttc", "NotoSansCJK-Bold.ttc", "NotoSerifCJK-Bold.ttc"],
    "latin": ["NotoSans-Bold.ttf", "DejaVuSans-Bold.ttf"],
    "latin_display": ["NotoSansDisplay-Bold.ttf", "NotoSans-Bold.ttf", "DejaVuSans-Bold.ttf"],
}


@lru_cache(maxsize=None)
def _find_font(name: str) -> str | None:
    for d in FONT_DIRS:
        for p in Path(d).rglob(name):
            return str(p)
    return None


@lru_cache(maxsize=256)
def font_for(script: str, size: int, display: bool = False) -> ImageFont.FreeTypeFont:
    keys = [f"{script}_display", script] if display else [script]
    for k in keys:
        for f in FONT_FILES.get(k, []):
            p = _find_font(f)
            if p:
                return ImageFont.truetype(p, size)
    for f in FONT_FILES["latin"]:
        p = _find_font(f)
        if p:
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


# --------------------------------------------------------------------------- scripts / bidi


def char_script(ch: str) -> str | None:
    o = ord(ch)
    if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0x08A0 <= o <= 0x08FF or 0xFB50 <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF:
        return "arabic"
    if 0x0590 <= o <= 0x05FF:
        return "arabic"  # Hebrew: RTL, rendered with fallback font
    if (0x3040 <= o <= 0x30FF or 0x3400 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF or 0xF900 <= o <= 0xFAFF
            or 0xFF00 <= o <= 0xFFEF or 0x3000 <= o <= 0x303F):
        return "cjk"
    if ch.isalpha():
        return "latin"
    return None


def word_script(word: str) -> str:
    counts: dict[str, int] = {}
    for ch in word:
        s = char_script(ch)
        if s:
            counts[s] = counts.get(s, 0) + 1
    if not counts:
        return "neutral"
    return max(counts, key=counts.get)


def is_rtl_text(text: str) -> bool:
    """RTL if the first strong character is Arabic, or Arabic letters outnumber the others
    (so 'Bistro POS... نحو قصة نجاح جديدة' is laid out as an Arabic sentence)."""
    counts = {"arabic": 0, "other": 0}
    first = None
    for ch in text:
        s = char_script(ch)
        if s is None:
            continue
        first = first or s
        counts["arabic" if s == "arabic" else "other"] += 1
    return first == "arabic" or counts["arabic"] > counts["other"]


_CJK_PUNCT = set("、。！？，．：；」』）】〉》")


def tokenize(text: str) -> list[str]:
    """Split into display units: words for spaced scripts, short character groups for CJK."""
    units: list[str] = []
    for raw in text.split():
        if word_script(raw) == "cjk" and len(raw) > 3:
            buf = ""
            for ch in raw:
                buf += ch
                if len(buf) >= 2 and ch not in _CJK_PUNCT:
                    units.append(buf)
                    buf = ""
                elif ch in _CJK_PUNCT:
                    units.append(buf)
                    buf = ""
            if buf:
                if units and all(c in _CJK_PUNCT for c in buf):
                    units[-1] += buf
                else:
                    units.append(buf)
        else:
            units.append(raw)
    return units


MARK_RE = re.compile(r"\[([^\]]+)\]|\*([^*]+)\*")


def parse_markup(text: str) -> tuple[str, set[int]]:
    """Return (plain text, indexes of highlighted units)."""
    plain_parts, hl_spans = [], []
    pos = 0
    for m in MARK_RE.finditer(text):
        plain_parts.append(text[pos:m.start()])
        inner = m.group(1) or m.group(2)
        start_units = len(tokenize("".join(plain_parts)))
        n = len(tokenize(inner))
        hl_spans.append((start_units, n))
        plain_parts.append(inner)
        pos = m.end()
    plain_parts.append(text[pos:])
    plain = "".join(plain_parts).replace("…", "...")
    idx = set()
    for s, n in hl_spans:
        idx.update(range(s, s + n))
    return plain, idx


def strip_markup(text: str) -> str:
    return parse_markup(text)[0]


# --------------------------------------------------------------------------- word sprites


@dataclass
class Sprite:
    text: str
    script: str
    rgba: np.ndarray            # float32 BGRA, premultiplied=False
    width: int
    height: int
    baseline: int
    highlighted: bool = False
    x: int = 0                  # position inside its line
    line: int = 0
    order: int = 0              # logical (reading) order


def _render_word(word: str, size: int, color, stroke: int, stroke_color, display: bool, ss: int = 2) -> Sprite:
    script = word_script(word)
    sc = "latin" if script == "neutral" else script
    f = font_for(sc, size * ss, display)
    direction = "rtl" if sc == "arabic" else "ltr"
    d = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    kwargs = {"direction": direction, "language": "ar"} if sc == "arabic" else {}
    try:
        bbox = d.textbbox((0, 0), word, font=f, stroke_width=stroke * ss, **kwargs)
    except Exception:  # raqm missing
        kwargs = {}
        bbox = d.textbbox((0, 0), word, font=f, stroke_width=stroke * ss)
    asc, desc = f.getmetrics()
    pad = sprite_pad(size, stroke) * ss
    w = bbox[2] - bbox[0] + 2 * pad
    h = asc + desc + 2 * pad
    img = Image.new("RGBA", (max(1, w), max(1, h)), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((pad - bbox[0], pad), word, font=f, fill=tuple(color) + (255,),
                             stroke_width=stroke * ss, stroke_fill=tuple(stroke_color) + (255,), **kwargs)
    arr = np.asarray(img).astype(np.float32) / 255.0
    arr = cv2.resize(arr, (max(1, w // ss), max(1, h // ss)), interpolation=cv2.INTER_AREA)
    arr = arr[..., [2, 1, 0, 3]]
    return Sprite(word, script, arr, arr.shape[1], arr.shape[0], (pad + asc) // ss)


@lru_cache(maxsize=4096)
def _cached_word(word, size, color, stroke, stroke_color, display):
    return _render_word(word, size, color, stroke, stroke_color, display)


def word_sprite(word, size, color=(255, 255, 255), stroke=0, stroke_color=(0, 0, 0), display=False) -> Sprite:
    s = _cached_word(word, int(size), tuple(color), int(stroke), tuple(stroke_color), bool(display))
    return Sprite(s.text, s.script, s.rgba, s.width, s.height, s.baseline)


def sprite_pad(size: int, stroke: int = 0) -> int:
    return max(2, round(size * 0.07)) + stroke


def space_width(size: int) -> int:
    return max(4, int(size * 0.28))


# --------------------------------------------------------------------------- layout


@dataclass
class Layout:
    sprites: list[Sprite]
    lines: list[list[Sprite]]
    line_widths: list[int]
    line_height: int
    rtl: bool
    width: int = 0
    height: int = 0
    units: list[str] = field(default_factory=list)


def _visual_order(sprites: list[Sprite], rtl: bool) -> list[Sprite]:
    """Word-level bidi: in an RTL line, consecutive LTR words keep their own order."""
    if not rtl:
        return sprites
    runs: list[list[Sprite]] = []
    for s in sprites:
        ltr = s.script in ("latin", "cjk") or (s.script == "neutral" and any(c.isdigit() for c in s.text))
        if runs and ltr and runs[-1][0].script != "arabic" and runs[-1][-1].script != "arabic":
            runs[-1].append(s)
        else:
            runs.append([s])
    out: list[Sprite] = []
    for run in reversed(runs):
        out.extend(run)
    return out


def layout_text(text: str, size: int, max_width: int, color=(255, 255, 255), highlight=(255, 198, 51),
                stroke=0, stroke_color=(0, 0, 0), display=False, max_lines: int = 3,
                line_spacing: float = 1.12) -> Layout:
    """Lay out (possibly marked-up) text into centred lines of word sprites."""
    paragraphs = text.replace("\\N", "\n").split("\n")
    all_units: list[str] = []
    hl_all: set[int] = set()
    forced_breaks: list[int] = []
    for p in paragraphs:
        plain, hl = parse_markup(p)
        base = len(all_units)
        units = tokenize(plain)
        all_units.extend(units)
        hl_all.update(base + i for i in hl)
        forced_breaks.append(len(all_units))
    rtl = is_rtl_text(" ".join(all_units))
    if rtl:  # trailing punctuation of an LTR run inside RTL text belongs on the run's left side
        i = 0
        while i < len(all_units):
            if word_script(all_units[i]) in ("latin", "cjk"):
                j = i
                while j + 1 < len(all_units) and word_script(all_units[j + 1]) in ("latin", "cjk", "neutral") \
                        and not any(char_script(c) == "arabic" for c in all_units[j + 1]):
                    j += 1
                m = re.search(r"[.!?,:;…。、！？]+$", all_units[j])
                if m and j + 1 < len(all_units):
                    all_units[j] = all_units[j][:m.start()]
                    all_units[i] = m.group(0) + all_units[i]
                i = j + 1
            else:
                i += 1
    sprites = []
    for i, u in enumerate(all_units):
        hlw = i in hl_all
        s = word_sprite(u, size, highlight if hlw else color, stroke, stroke_color, display)
        s.highlighted, s.order = hlw, i
        sprites.append(s)
    pd = sprite_pad(size, stroke)
    sp = max(1, space_width(size) - 2 * pd)

    def gap(a, b):
        return -pd if (a.script == "cjk" and b.script == "cjk") else sp
    # greedy wrap in logical order (respect forced breaks)
    lines: list[list[Sprite]] = [[]]
    cur = 0
    for i, s in enumerate(sprites):
        need = s.width + (gap(lines[-1][-1], s) if lines[-1] else 0)
        if lines[-1] and cur + need > max_width:
            lines.append([])
            cur = 0
            need = s.width
        lines[-1].append(s)
        cur += need
        if (i + 1) in forced_breaks and i + 1 < len(sprites):
            lines.append([])
            cur = 0
    lines = [ln for ln in lines if ln]
    line_h = int(max([s.height for s in sprites] + [size]) * line_spacing)
    widths = []
    for li, ln in enumerate(lines):
        x = 0
        prev = None
        for s in _visual_order(ln, rtl and any(t.script == "arabic" for t in ln)):
            if prev is not None:
                x += gap(prev, s)
            s.x, s.line = x, li
            x += s.width
            prev = s
        widths.append(max(0, x))
    lay = Layout(sprites, lines, widths, line_h, rtl, max(widths or [0]), line_h * len(lines), all_units)
    return lay


# --------------------------------------------------------------------------- compositing helpers


def blit(frame: np.ndarray, rgba: np.ndarray, x: int, y: int, alpha: float = 1.0, scale: float = 1.0) -> None:
    """Alpha-blend a BGRA float sprite onto a BGR float frame (in place), optional scale about centre."""
    if alpha <= 0.001:
        return
    if abs(scale - 1.0) > 0.01:
        h, w = rgba.shape[:2]
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        rgba = cv2.resize(rgba, (nw, nh), interpolation=cv2.INTER_LINEAR)
        x -= (nw - w) // 2
        y -= (nh - h) // 2
    H, W = frame.shape[:2]
    h, w = rgba.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    s = rgba[y0 - y:y1 - y, x0 - x:x1 - x]
    a = s[..., 3:4] * alpha
    frame[y0:y1, x0:x1] = frame[y0:y1, x0:x1] * (1 - a) + s[..., :3] * a


def rounded_rect(frame: np.ndarray, x0: int, y0: int, x1: int, y1: int, r: int, color_bgr, alpha: float) -> None:
    if alpha <= 0 or x1 <= x0 or y1 <= y0:
        return
    H, W = frame.shape[:2]
    pad = 2
    bx0, by0, bx1, by1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    if bx1 <= bx0 or by1 <= by0:
        return
    mask = np.zeros((by1 - by0, bx1 - bx0), np.float32)
    r = max(0, min(r, (x1 - x0) // 2, (y1 - y0) // 2))
    ox, oy = x0 - bx0, y0 - by0
    w, h = x1 - x0, y1 - y0
    cv2.rectangle(mask, (ox + r, oy), (ox + w - r, oy + h), 1.0, -1)
    cv2.rectangle(mask, (ox, oy + r), (ox + w, oy + h - r), 1.0, -1)
    for cx, cy in ((ox + r, oy + r), (ox + w - r, oy + r), (ox + r, oy + h - r), (ox + w - r, oy + h - r)):
        cv2.circle(mask, (cx, cy), r, 1.0, -1, cv2.LINE_AA)
    mask = cv2.GaussianBlur(mask, (3, 3), 0)[..., None] * alpha
    col = np.array(color_bgr, np.float32)
    frame[by0:by1, bx0:bx1] = frame[by0:by1, bx0:bx1] * (1 - mask) + col * mask


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def hex_bgr01(h: str) -> tuple[float, float, float]:
    r, g, b = hex_rgb(h)
    return (b / 255, g / 255, r / 255)


def text_width_units(units: list[str]) -> list[int]:
    """Rough relative 'speaking length' per unit (for distributing timings)."""
    out = []
    for u in units:
        n = sum(1 for c in u if unicodedata.category(c)[0] in "LN")
        out.append(max(1, n))
    return out
