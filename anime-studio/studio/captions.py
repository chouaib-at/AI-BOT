"""Animated captions + overlays compositor (shared by Caption Studio and the generator).

Cue format (JSON):
    {"start": 3.31, "end": 6.9, "text": "سأسيطر على مدينة عنابة [بفوضى الأوراق!]",
     "words": [{"start": .., "end": ..}, ...],   # optional exact word timings (Whisper / TTS)
     "highlight": "#ff4d5e"}                     # optional per-cue highlight colour

Overlay format: see OVERLAY_TYPES below.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from . import text as tx

# --------------------------------------------------------------------------- style presets

STYLES: dict[str, dict] = {
    "pop": {  # word-by-word, growing dark box, keyword highlight (the 'modern' look)
        "label": "Pop · word by word", "reveal": "word", "box": True, "box_color": "#0e0f12", "box_alpha": 0.62,
        "size": 0.058, "y": 0.86, "color": "#ffffff", "highlight": "#ffc633", "stroke": 0, "max_width": 0.86,
        "display": False, "chunk": 0, "active_scale": 1.0, "dim": 1.0,
    },
    "karaoke": {  # full line, active word lights up
        "label": "Karaoke · active word", "reveal": "line", "box": True, "box_color": "#0e0f12", "box_alpha": 0.55,
        "size": 0.056, "y": 0.86, "color": "#ffffff", "highlight": "#ffc633", "stroke": 0, "max_width": 0.86,
        "display": False, "chunk": 0, "active_scale": 1.1, "dim": 0.55, "active_color": "#ffc633",
    },
    "impact": {  # TikTok / Reels: big bold 1–3 words, heavy outline, active word coloured
        "label": "Impact · big bold chunks", "reveal": "word", "box": False, "size": 0.085, "y": 0.72,
        "color": "#ffffff", "highlight": "#ffd400", "stroke": 4, "stroke_color": "#000000", "max_width": 0.8,
        "display": True, "chunk": 3, "active_scale": 1.12, "dim": 1.0, "active_color": "#ffd400", "pop": 0.35,
    },
    "classic": {  # cinema subtitle
        "label": "Classic · cinema", "reveal": "line", "box": False, "size": 0.05, "y": 0.9, "color": "#ffffff",
        "highlight": "#ffe08a", "stroke": 2, "stroke_color": "#000000", "max_width": 0.9, "display": False,
        "chunk": 0, "active_scale": 1.0, "dim": 1.0, "shadow": True,
    },
    "neon": {
        "label": "Neon glow", "reveal": "word", "box": False, "size": 0.062, "y": 0.84, "color": "#ffffff",
        "highlight": "#38e8ff", "stroke": 0, "max_width": 0.86, "display": True, "chunk": 0, "active_scale": 1.0,
        "dim": 1.0, "glow": "#38e8ff",
    },
    "boxed": {  # each word in its own coloured pill
        "label": "Boxed words", "reveal": "word", "box": False, "word_box": "#ffc633", "word_box_text": "#111111",
        "size": 0.06, "y": 0.82, "color": "#ffffff", "highlight": "#ff4d5e", "stroke": 0, "max_width": 0.86,
        "display": True, "chunk": 4, "active_scale": 1.0, "dim": 1.0,
    },
}


def style_with(name: str, overrides: dict | None = None) -> dict:
    st = dict(STYLES.get(name, STYLES["pop"]))
    for k, v in (overrides or {}).items():
        if v is not None and v != "":
            st[k] = v
    return st


def smooth(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def ease_out_back(x: float, s: float = 1.7) -> float:
    x = max(0.0, min(1.0, x)) - 1
    return 1 + x * x * ((s + 1) * x + s)


# --------------------------------------------------------------------------- timing


def distribute_times(units: list[str], start: float, end: float, speed: float = 1.0) -> list[tuple[float, float]]:
    """Speech-like word timings when no alignment is known."""
    w = tx.text_width_units(units)
    total = sum(w) or 1
    dur = max(0.2, end - start)
    span = min(dur * 0.9, total * 0.075 / speed + 0.25 * len(units) / speed)
    span = max(span, min(dur * 0.6, 0.18 * len(units)))
    out, acc = [], 0.0
    for wi in w:
        a = start + span * acc / total
        acc += wi
        out.append((a, start + span * acc / total))
    return out


def cue_unit_times(cue: dict, units: list[str]) -> list[tuple[float, float]]:
    words = cue.get("words") or []
    if words and len(words) == len(units):
        return [(float(w["start"]), float(w["end"])) for w in words]
    if words:  # different tokenisation: stretch alignment proportionally
        a, b = float(words[0]["start"]), float(words[-1]["end"])
        return distribute_times(units, a, max(b, a + 0.3), speed=1.0 if b - a > 0.3 else 2)
    return distribute_times(units, float(cue["start"]), float(cue["end"]), float(cue.get("speed", 1.0)))


def chunk_cues(cues: list[dict], n: int) -> list[dict]:
    """Split cues into sub-cues of <= n units (for 'impact'-style captions)."""
    out = []
    for c in cues:
        plain_lines = c["text"].replace("\\N", " ").replace("\n", " ")
        units_markup = plain_lines.split()
        plain, _ = tx.parse_markup(plain_lines)
        units = tx.tokenize(plain)
        times = cue_unit_times(c, units)
        if len(units) <= n or len(units_markup) != len(units):
            out.append(c)
            continue
        for i in range(0, len(units), n):
            sub = " ".join(units_markup[i:i + n])
            st = times[i][0]
            en = times[min(len(units), i + n) - 1][1] if i + n < len(units) else float(c["end"])
            en = max(en, times[min(len(units) - 1, i + n)][0] if i + n < len(units) else en)
            out.append({**c, "text": sub, "start": st, "end": en,
                        "words": [{"start": a, "end": b} for a, b in times[i:i + n]]})
    return out


# --------------------------------------------------------------------------- caption track


@dataclass
class PreparedCue:
    start: float
    end: float
    layout: tx.Layout
    times: list[tuple[float, float]]
    style: dict
    active_sprites: dict


class CaptionTrack:
    def __init__(self, cues: list[dict], W: int, H: int, style: str | dict = "pop", overrides: dict | None = None):
        self.W, self.H = W, H
        st = style if isinstance(style, dict) else style_with(style, overrides)
        self.style = st
        if st.get("chunk"):
            cues = chunk_cues(cues, int(st["chunk"]))
        self.cues = [self._prepare(c) for c in cues if str(c.get("text", "")).strip()]

    def _prepare(self, c: dict) -> PreparedCue:
        st = dict(self.style)
        if c.get("highlight"):
            st["highlight"] = c["highlight"]
        size = int(st["size"] * min(self.H, self.W * 1.15))
        color = tx.hex_rgb(st["color"])
        hl = tx.hex_rgb(st["highlight"])
        stroke = int(st.get("stroke", 0) * size / 50)
        sc = tx.hex_rgb(st.get("stroke_color", "#000000"))
        if st.get("word_box"):
            color = hl_text = tx.hex_rgb(st.get("word_box_text", "#111111"))
            hl = hl_text
        lay = tx.layout_text(c["text"], size, int(self.W * st["max_width"]), color, hl, stroke, sc, st.get("display", False))
        times = cue_unit_times(c, lay.units)
        active = {}
        if st.get("active_color"):
            ac = tx.hex_rgb(st["active_color"])
            for s in lay.sprites:
                spr = tx.word_sprite(s.text, size, ac, stroke, sc, st.get("display", False))
                active[s.order] = spr
        return PreparedCue(float(c["start"]), float(c["end"]), lay, times, st, active)

    def draw(self, frame: np.ndarray, t: float) -> None:
        for pc in self.cues:
            if pc.start - 0.05 <= t < pc.end + 0.15:
                self._draw_cue(frame, pc, t)

    def _draw_cue(self, frame, pc: PreparedCue, t: float) -> None:
        st, lay = pc.style, pc.layout
        W, H = self.W, self.H
        fade_out = smooth((pc.end + 0.15 - t) / 0.15)
        fade_in = smooth((t - pc.start + 0.05) / 0.15)
        word_mode = st["reveal"] == "word"
        top = int(st["y"] * H - lay.height / 2)
        top = min(top, H - lay.height - int(H * 0.03))
        # visibility per sprite
        vis = {}
        active = -1
        for s in lay.sprites:
            a, _ = pc.times[s.order]
            if word_mode:
                vis[s.order] = smooth((t - a) / 0.14)
            else:
                vis[s.order] = fade_in
            if t >= a:
                active = s.order
        pad_x, pad_y = int(lay.line_height * 0.32), int(lay.line_height * 0.06)
        # backgrounds
        if st.get("box"):
            for li, line in enumerate(lay.lines):
                shown = [s for s in line if vis[s.order] > 0.01]
                if not shown:
                    continue
                lx = (W - lay.line_widths[li]) // 2
                x0 = lx + min(s.x for s in shown) - pad_x
                x1 = lx + max(s.x + s.width for s in shown) + pad_x
                y0 = top + li * lay.line_height + pad_y
                y1 = y0 + lay.line_height - pad_y
                tx.rounded_rect(frame, x0, y0, x1, y1, int(lay.line_height * 0.22), tx.hex_bgr01(st["box_color"]),
                                st["box_alpha"] * fade_out * max(vis[s.order] for s in shown))
        for s in lay.sprites:
            v = vis[s.order] * fade_out
            if v <= 0.01:
                continue
            lx = (W - lay.line_widths[s.line]) // 2
            x = lx + s.x
            y = top + s.line * lay.line_height + (lay.line_height - s.height) // 2
            scale = 1.0
            if word_mode:
                y += int((1 - vis[s.order]) * lay.line_height * 0.18)
                if st.get("pop"):
                    scale = 0.6 + 0.4 * ease_out_back(vis[s.order]) if vis[s.order] < 1 else 1.0
            sprite = s.rgba
            is_active = s.order == active and t < pc.end
            if st.get("word_box"):
                bc = st["highlight"] if s.highlighted else st["word_box"]
                tx.rounded_rect(frame, x - pad_x // 2, y + pad_y, x + s.width + pad_x // 2, y + s.height - pad_y,
                                int(s.height * 0.2), tx.hex_bgr01(bc), 0.95 * v)
            if st.get("glow"):
                g = cv2.GaussianBlur(sprite[..., 3], (0, 0), max(2, s.height / 10))
                glow = np.dstack([np.full_like(g, c) for c in tx.hex_bgr01(st["glow"])] + [np.clip(g * 1.4, 0, 1)])
                tx.blit(frame, glow.astype(np.float32), x, y, v * 0.9)
            if st.get("shadow"):
                sh = sprite.copy()
                sh[..., :3] = 0
                tx.blit(frame, sh, x + 2, y + 2, v * 0.6)
            if is_active and s.order in pc.active_sprites and not s.highlighted:
                sprite = pc.active_sprites[s.order].rgba
            dim = 1.0 if (is_active or st.get("dim", 1.0) >= 1.0 or t >= pc.times[s.order][1] or s.highlighted) else st["dim"]
            if st["reveal"] == "line" and st.get("dim", 1) < 1 and t < pc.times[s.order][0]:
                dim = st["dim"]
            if is_active and st.get("active_scale", 1.0) > 1:
                scale *= 1 + (st["active_scale"] - 1) * smooth((t - pc.times[s.order][0]) / 0.08)
            tx.blit(frame, sprite, x, y, v * dim, scale)


# --------------------------------------------------------------------------- overlays

OVERLAY_TYPES = {
    "location": "map pin + place name + subtitle  {title, subtitle, position}",
    "logo": "image watermark  {image, position, size, opacity}",
    "lower_third": "name/title bar  {title, subtitle, accent}",
    "title": "big animated title  {text, y, size}",
    "cta": "call-to-action end card  {title, subtitle, button, accent}",
    "progress": "thin progress bar  {accent}",
}


class OverlayTrack:
    def __init__(self, overlays: list[dict], W: int, H: int, base: Path | None = None, duration: float = 0):
        self.W, self.H, self.base, self.duration = W, H, base or Path("."), duration
        self.items = [self._prepare(o) for o in overlays or []]

    def _u(self) -> float:
        return min(self.W, self.H * 1.15) / 720  # unit scale

    def _prepare(self, o: dict) -> dict:
        o = dict(o)
        o.setdefault("start", 0.0)
        o.setdefault("end", 1e9)
        u = self._u()
        accent = tx.hex_rgb(o.get("accent", "#ffc633"))
        kind = o.get("type")
        if kind == "location":
            o["_title"] = tx.layout_text(o.get("title", ""), int(40 * u), self.W, (255, 255, 255), accent, display=True)
            o["_sub"] = tx.layout_text(o.get("subtitle", ""), int(16 * u), self.W, (255, 255, 255), accent) if o.get("subtitle") else None
        elif kind == "lower_third":
            o["_title"] = tx.layout_text(o.get("title", ""), int(34 * u), int(self.W * 0.7), (255, 255, 255), accent, display=True)
            o["_sub"] = tx.layout_text(o.get("subtitle", ""), int(20 * u), int(self.W * 0.7), (220, 220, 225), accent) if o.get("subtitle") else None
        elif kind == "title":
            o["_title"] = tx.layout_text(o.get("text", ""), int(o.get("size", 0.11) * self.H), int(self.W * 0.88),
                                         tx.hex_rgb(o.get("color", "#ffffff")), accent, stroke=int(3 * u), display=True)
        elif kind == "cta":
            o["_title"] = tx.layout_text(o.get("title", ""), int(54 * u), int(self.W * 0.85), (255, 255, 255), accent, stroke=int(2 * u), display=True)
            o["_sub"] = tx.layout_text(o.get("subtitle", ""), int(24 * u), int(self.W * 0.85), (235, 235, 240), accent) if o.get("subtitle") else None
            o["_btn"] = tx.layout_text(o.get("button", ""), int(26 * u), int(self.W * 0.8), tx.hex_rgb(o.get("button_text", "#111111")), accent, display=True) if o.get("button") else None
        elif kind == "logo" and o.get("image"):
            p = self.base / o["image"]
            img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
            if img is not None:
                if img.ndim == 2:
                    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
                if img.shape[2] == 3:
                    img = np.concatenate([img, np.full(img.shape[:2] + (1,), 255, img.dtype)], 2)
                target_w = int(self.W * float(o.get("size", 0.14)))
                sc = target_w / img.shape[1]
                img = cv2.resize(img, (target_w, max(1, int(img.shape[0] * sc))), interpolation=cv2.INTER_AREA)
                o["_img"] = img.astype(np.float32) / 255
        return o

    def draw(self, frame: np.ndarray, t: float) -> None:
        for o in self.items:
            if o["start"] <= t < o["end"]:
                getattr(self, "_draw_" + o.get("type", "x"), lambda *a: None)(frame, o, t)

    def _env(self, o, t, fade=0.35):
        end = o["end"] if o["end"] < 1e8 else (self.duration or 1e9)
        return smooth((t - o["start"]) / fade), smooth((end - t) / fade)

    # ---- individual overlays
    def _blit_layout(self, frame, lay: tx.Layout, x_left: int, y_top: int, alpha: float, align: str = "left"):
        for s in lay.sprites:
            lw = lay.line_widths[s.line]
            lx = x_left if align == "left" else (x_left - lw if align == "right" else x_left - lw // 2)
            tx.blit(frame, s.rgba, lx + s.x, y_top + s.line * lay.line_height + (lay.line_height - s.height) // 2, alpha)

    def _shadow_box(self, frame, x0, y0, x1, y1, alpha):
        H, W = frame.shape[:2]
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if x1 <= x0 or y1 <= y0:
            return
        m = np.zeros((H, W), np.float32)
        cv2.rectangle(m, (x0, y0), (x1, y1), 1.0, -1)
        sig = max(4.0, (y1 - y0) * 0.45)
        m = cv2.GaussianBlur(m, (0, 0), sig)[..., None] * alpha
        frame *= (1 - m)

    def _draw_location(self, frame, o, t):
        a_in, a_out = self._env(o, t)
        al = a_in * a_out
        u = self._u()
        right = o.get("position", "top_left").endswith("right")
        slide = int((1 - a_in) * 30 * u) * (1 if right else -1)
        mx, my = int(28 * u), int(24 * u)
        tl, sub = o["_title"], o.get("_sub")
        block_w = int(38 * u) + max(tl.width, sub.width if sub else 0)
        x0 = (self.W - mx - block_w if right else mx) + slide
        self._shadow_box(frame, x0 + int(6 * u), my + int(8 * u), x0 + block_w - int(4 * u),
                         my + tl.height + (sub.height if sub else 0) - int(6 * u), 0.55 * al)
        # pin
        cx, cy, r = x0 + int(13 * u), my + int(tl.height * 0.45), int(11 * u)
        acc = tx.hex_bgr01(o.get("accent", "#ffc633"))
        pin = frame.copy()
        cv2.circle(pin, (cx, cy), r, acc, -1, cv2.LINE_AA)
        pts = np.array([[cx - int(r * 0.85), cy + int(r * 0.5)], [cx + int(r * 0.85), cy + int(r * 0.5)], [cx, cy + int(r * 2.1)]], np.int32)
        cv2.fillConvexPoly(pin, pts, acc, cv2.LINE_AA)
        cv2.circle(pin, (cx, cy), max(2, int(r * 0.4)), (0.05, 0.08, 0.12), -1, cv2.LINE_AA)
        frame[:] = frame * (1 - al) + pin * al
        self._blit_layout(frame, tl, x0 + int(34 * u), my, al)
        if sub:
            self._blit_layout(frame, sub, x0 + int(36 * u), my + tl.height - int(4 * u), al * smooth((t - o["start"] - 0.15) / 0.35))

    def _draw_lower_third(self, frame, o, t):
        a_in, a_out = self._env(o, t, 0.4)
        al = a_in * a_out
        u = self._u()
        tl, sub = o["_title"], o.get("_sub")
        w = max(tl.width, sub.width if sub else 0) + int(40 * u)
        h = tl.height + (sub.height if sub else 0) + int(16 * u)
        x0 = int(self.W * 0.05)
        y0 = int(self.H * 0.68)
        wv = int(w * smooth((t - o["start"]) / 0.45))
        tx.rounded_rect(frame, x0, y0, x0 + wv, y0 + h, int(8 * u), (0.06, 0.06, 0.07), 0.78 * a_out)
        tx.rounded_rect(frame, x0, y0, x0 + int(6 * u), y0 + h, int(3 * u), tx.hex_bgr01(o.get("accent", "#ffc633")), al)
        if wv > w * 0.6:
            ta = smooth((wv / w - 0.6) / 0.4) * a_out
            self._blit_layout(frame, tl, x0 + int(20 * u), y0 + int(6 * u), ta)
            if sub:
                self._blit_layout(frame, sub, x0 + int(21 * u), y0 + int(4 * u) + tl.height, ta)

    def _draw_title(self, frame, o, t):
        a_in, a_out = self._env(o, t, 0.3)
        lay = o["_title"]
        sc = 0.7 + 0.3 * ease_out_back(smooth((t - o["start"]) / 0.4))
        y = int(o.get("y", 0.45) * self.H - lay.height / 2)
        for s in lay.sprites:
            lx = (self.W - lay.line_widths[s.line]) // 2
            tx.blit(frame, s.rgba, lx + s.x, y + s.line * lay.line_height, a_in * a_out, sc)

    def _draw_cta(self, frame, o, t):
        a_in, a_out = self._env(o, t, 0.4)
        al = a_in * a_out
        u = self._u()
        tl, sub, btn = o["_title"], o.get("_sub"), o.get("_btn")
        total = tl.height + (sub.height if sub else 0) + (int(btn.height * 1.6) if btn else 0)
        y = int(self.H * o.get("y", 0.62) - total / 2) + int((1 - a_in) * 30 * u)
        self._shadow_box(frame, 0, y - int(30 * u), self.W, y + total + int(30 * u), 0.55 * al)
        self._blit_layout(frame, tl, self.W // 2, y, al, "center")
        y += tl.height
        if sub:
            self._blit_layout(frame, sub, self.W // 2, y, al, "center")
            y += sub.height
        if btn:
            p = smooth((t - o["start"] - 0.3) / 0.4) * a_out
            pulse = 1 + 0.04 * math.sin((t - o["start"]) * 5)
            bw, bh = int((btn.width + 60 * u) * pulse), int(btn.height * 1.25 * pulse)
            cx, cy = self.W // 2, y + int(btn.height * 0.85)
            tx.rounded_rect(frame, cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2, bh // 2,
                            tx.hex_bgr01(o.get("accent", "#ffc633")), p)
            self._blit_layout(frame, btn, cx, cy - btn.height // 2, p, "center")

    def _draw_logo(self, frame, o, t):
        img = o.get("_img")
        if img is None:
            return
        a_in, a_out = self._env(o, t, 0.4)
        u = self._u()
        m = int(22 * u)
        pos = o.get("position", "top_right")
        h, w = img.shape[:2]
        x = self.W - w - m if "right" in pos else (m if "left" in pos else (self.W - w) // 2)
        y = m if "top" in pos else (self.H - h - m if "bottom" in pos else (self.H - h) // 2)
        tx.blit(frame, img, x, y, a_in * a_out * float(o.get("opacity", 0.92)))

    def _draw_progress(self, frame, o, t):
        if not self.duration:
            return
        h = max(3, int(4 * self._u()))
        w = int(self.W * min(1.0, t / self.duration))
        frame[self.H - h:, :w] = frame[self.H - h:, :w] * 0.2 + np.array(tx.hex_bgr01(o.get("accent", "#ffc633"))) * 0.8


# --------------------------------------------------------------------------- subtitle file export


def _ts(t: float, sep: str = ",") -> str:
    t = max(0.0, t)
    return f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{int(t % 60):02d}{sep}{int(round((t % 1) * 1000)) % 1000:03d}"


def to_srt(cues: list[dict]) -> str:
    out = []
    for i, c in enumerate(cues, 1):
        lines = tx.strip_markup(c["text"].replace("\\N", "\n")).split("\n")
        rtl = tx.is_rtl_text(c["text"])
        lines = ["\u200f" + ln + "\u200f" if rtl else ln for ln in lines]
        out.append(f"{i}\n{_ts(c['start'])} --> {_ts(c['end'])}\n" + "\n".join(lines) + "\n")
    return "\n".join(out)


def to_vtt(cues: list[dict]) -> str:
    body = to_srt(cues).replace(",", ".")
    blocks = [b.split("\n", 1)[1] for b in body.strip().split("\n\n") if "\n" in b]
    return "WEBVTT\n\n" + "\n\n".join(blocks) + "\n"


def segment_words(words: list[dict], max_chars: int = 42, max_dur: float = 3.6, gap: float = 0.6) -> list[dict]:
    """Group timed words (Whisper) into readable caption cues."""
    cues, cur = [], []

    def flush():
        if cur:
            cues.append({"start": cur[0]["start"], "end": cur[-1]["end"],
                         "text": "".join(w["word"] for w in cur).strip() if _no_space(cur) else
                         " ".join(w["word"].strip() for w in cur),
                         "words": [{"start": w["start"], "end": w["end"]} for w in cur]})
            cur.clear()

    for w in words:
        if cur:
            text_len = sum(len(x["word"]) for x in cur)
            if (w["start"] - cur[-1]["end"] > gap or text_len + len(w["word"]) > max_chars
                    or w["end"] - cur[0]["start"] > max_dur or cur[-1]["word"].strip()[-1:] in ".!?。！？"):
                flush()
        cur.append(w)
    flush()
    return cues


def _no_space(ws):
    return all(tx.word_script(w["word"]) in ("cjk", "neutral") for w in ws)
