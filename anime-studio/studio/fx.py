"""Anime-style camera moves and effects, applied per frame with OpenCV/numpy.

Every effect is deterministic for a given (shot seed, frame index), so a render
is reproducible. Frames are float32 BGR in [0, 1].
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

# --------------------------------------------------------------------------- easing / camera

EASE = {
    "linear": lambda x: x,
    "in": lambda x: x * x,
    "out": lambda x: 1 - (1 - x) ** 2,
    "inout": lambda x: 3 * x * x - 2 * x * x * x,
    "snap": lambda x: 1 - (1 - min(1.0, x / 0.3)) ** 3,  # fast punch-in then hold
}


def camera_params(move: str, p: float, amount: float) -> tuple[float, float, float, float]:
    """Return (zoom, offset_x, offset_y, rotation_deg) for progress p in [0,1].

    offset is in [-1, 1] of the available slack created by the zoom."""
    a = amount
    if move == "zoom_in":
        return 1 + a * p, 0, 0, 0
    if move == "zoom_out":
        return 1 + a * (1 - p), 0, 0, 0
    if move == "push":  # violent snap zoom
        return 1 + a * 1.6 * p, 0, 0, 0
    if move == "pan_left":
        return 1 + a, 1 - 2 * p, 0, 0
    if move == "pan_right":
        return 1 + a, -1 + 2 * p, 0, 0
    if move == "tilt_up":
        return 1 + a, 0, 1 - 2 * p, 0
    if move == "tilt_down":
        return 1 + a, 0, -1 + 2 * p, 0
    if move == "crane_up":  # reveal: rise while pulling back
        return 1 + a * (1 - p), 0, (1 - 2 * p) * 0.8, 0
    if move == "dutch":
        return 1 + a * 0.6 + a * 0.3 * p, 0, 0, -4 + 8 * p
    return 1 + a * 0.25, 0, 0, 0  # static: tiny overscan so shake never shows edges


def frame_from_canvas(canvas: np.ndarray, W: int, H: int, zoom: float, ox: float, oy: float,
                      rot: float, shake_xy=(0.0, 0.0)) -> np.ndarray:
    h, w = canvas.shape[:2]
    base = max(W / w, H / h)
    s = base * zoom
    slack_x = max(0.0, (w * s - W) / 2)
    slack_y = max(0.0, (h * s - H) / 2)
    # point of the source that lands on the output centre
    cx = w / 2 - (ox * slack_x) / s
    cy = h / 2 - (oy * slack_y) / s
    M = cv2.getRotationMatrix2D((cx, cy), rot, s)
    M[0, 2] += W / 2 - cx + shake_xy[0]
    M[1, 2] += H / 2 - cy + shake_xy[1]
    return cv2.warpAffine(canvas, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def shake_offset(rng_seed: int, i: int, fps: float, amount: float, W: int, p: float, decay: bool) -> tuple[float, float]:
    if amount <= 0:
        return 0.0, 0.0
    amp = amount * W * ((1 - p) ** 1.5 if decay else 1.0)
    t = i / fps
    # sum of incommensurate sines = organic handheld/impact shake
    sx = math.sin(t * 61.0 + rng_seed) * 0.6 + math.sin(t * 37.3 + rng_seed * 2) * 0.4
    sy = math.sin(t * 53.7 + rng_seed * 3) * 0.6 + math.sin(t * 29.1 + rng_seed * 5) * 0.4
    return sx * amp, sy * amp


# --------------------------------------------------------------------------- colour grading

GRADES = {
    #          B     G     R    lift  contrast sat
    "none":   (1.00, 1.00, 1.00, 0.00, 1.00, 1.00),
    "inferno": (0.70, 0.75, 1.25, 0.00, 1.15, 1.25),  # red apocalypse sky
    "gold":   (0.75, 1.02, 1.18, 0.02, 1.10, 1.20),   # heroic warm gold
    "dusk":   (0.95, 0.90, 1.12, 0.03, 1.05, 1.10),
    "night":  (1.20, 0.95, 0.80, 0.00, 1.10, 0.95),
    "dream":  (1.05, 1.05, 1.05, 0.06, 0.95, 1.15),
    "night_rain": (1.18, 1.02, 0.86, 0.00, 1.08, 0.85),   # cool teal night
    "warm":   (0.82, 0.98, 1.16, 0.03, 1.04, 1.08),       # golden boutique light
    "cinema": (1.04, 0.98, 1.02, 0.01, 1.10, 0.95),       # gentle teal-orange film look
}


def grade(img: np.ndarray, name: str) -> np.ndarray:
    if not name or name == "none":
        return img
    b, g, r, lift, con, sat = GRADES.get(name, GRADES["none"])
    out = img * np.array([b, g, r], np.float32)
    out = (out - 0.5) * con + 0.5 + lift
    lum = out.mean(axis=2, keepdims=True)
    out = lum + (out - lum) * sat
    return np.clip(out, 0, 1)


@lru_cache(maxsize=8)
def _vignette_mask(W: int, H: int, strength: float) -> np.ndarray:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / math.sqrt(2)
    return (1 - strength * np.clip(d, 0, 1) ** 2)[..., None].astype(np.float32)


def vignette(img, strength=0.45):
    return img * _vignette_mask(img.shape[1], img.shape[0], strength)


def bloom(img: np.ndarray, threshold=0.7, strength=0.6) -> np.ndarray:
    bright = np.clip((img - threshold) / (1 - threshold), 0, 1)
    k = max(3, int(img.shape[1] / 40) | 1)
    blur = cv2.GaussianBlur(bright, (k, k), 0)
    return np.clip(img + blur * strength, 0, 1)


def grain(img, rng, amount=0.03):
    n = rng.standard_normal(img.shape[:2]).astype(np.float32)[..., None] * amount
    return np.clip(img + n, 0, 1)


# --------------------------------------------------------------------------- overlays


def _hex_to_bgr(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return (b, g, r)


def lightning(img, seed: int, i: int, fps: float, color="#ff2a3a", rate=1.6) -> np.ndarray:
    """Random lightning strikes (~rate per second), each visible for 3 frames."""
    H, W = img.shape[:2]
    slot = int(i / fps * rate)
    rng = np.random.default_rng(seed * 1000 + slot)
    strike_frame = int((slot + rng.uniform(0, 0.6)) / rate * fps)
    age = i - strike_frame
    if not (0 <= age < 3):
        return img
    x = rng.uniform(0.1, 0.9) * W
    pts = [(x, 0.0)]
    y = 0.0
    while y < H * rng.uniform(0.6, 1.0):
        y += H * rng.uniform(0.04, 0.09)
        x += W * rng.uniform(-0.05, 0.05)
        pts.append((x, y))
    layer = np.zeros((H, W), np.float32)
    arr = np.array(pts, np.int32)
    cv2.polylines(layer, [arr], False, 1.0, max(2, W // 400), cv2.LINE_AA)
    for _ in range(3):  # branches
        j = rng.integers(1, len(pts))
        bx, by = pts[j]
        br = [(bx, by)]
        for _ in range(4):
            bx += W * rng.uniform(-0.06, 0.06)
            by += H * rng.uniform(0.03, 0.07)
            br.append((bx, by))
        cv2.polylines(layer, [np.array(br, np.int32)], False, 0.7, max(1, W // 700), cv2.LINE_AA)
    glow = cv2.GaussianBlur(layer, (0, 0), W / 120)
    fade = [1.0, 0.55, 0.25][age]
    col = np.array(_hex_to_bgr(color), np.float32)
    core = layer[..., None] * np.array([1, 1, 1], np.float32)
    out = img + (glow[..., None] * col * 2.2 + core) * fade
    out = out + col * 0.12 * fade  # sky lights up
    return np.clip(out, 0, 1)


def speedlines(img, seed: int, i: int, strength=0.55, center=(0.5, 0.5)) -> np.ndarray:
    """Anime 'focus lines' (集中線) converging on a point, redrawn every 2 frames."""
    H, W = img.shape[:2]
    rng = np.random.default_rng(seed * 7919 + i // 2)
    layer = np.zeros((H, W), np.float32)
    cx, cy = center[0] * W, center[1] * H
    R = math.hypot(W, H)
    for _ in range(90):
        ang = rng.uniform(0, 2 * math.pi)
        r0 = rng.uniform(0.32, 0.55) * min(W, H)
        thick = rng.uniform(0.004, 0.018) * R
        p0 = (cx + math.cos(ang) * r0, cy + math.sin(ang) * r0)
        p1 = (cx + math.cos(ang - thick / R) * R, cy + math.sin(ang - thick / R) * R)
        p2 = (cx + math.cos(ang + thick / R) * R, cy + math.sin(ang + thick / R) * R)
        cv2.fillConvexPoly(layer, np.array([p0, p1, p2], np.int32), 1.0, cv2.LINE_AA)
    return np.clip(img * (1 - layer[..., None] * strength) + layer[..., None] * strength, 0, 1)


def embers(img, seed: int, i: int, fps: float, color="#ff7a2a", count=70) -> np.ndarray:
    H, W = img.shape[:2]
    rng = np.random.default_rng(seed)
    xs = rng.uniform(0, W, count)
    ys = rng.uniform(0, H, count)
    sp = rng.uniform(0.05, 0.25, count) * H
    sz = rng.uniform(1, 3.2, count) * W / 1280
    ph = rng.uniform(0, 6.28, count)
    t = i / fps
    layer = np.zeros((H, W), np.float32)
    for k in range(count):
        y = (ys[k] - sp[k] * t) % H
        x = xs[k] + math.sin(t * 2 + ph[k]) * 12
        cv2.circle(layer, (int(x), int(y)), max(1, int(sz[k])), 0.6 + 0.4 * math.sin(t * 6 + ph[k]), -1, cv2.LINE_AA)
    glow = cv2.GaussianBlur(layer, (0, 0), 3)
    col = np.array(_hex_to_bgr(color), np.float32)
    return np.clip(img + (layer + glow * 1.5)[..., None] * col, 0, 1)


def shockwave(img, p_local: float, color="#ffd36a") -> np.ndarray:
    """Expanding energy ring, p_local in [0,1] over its lifetime."""
    if not 0 <= p_local <= 1:
        return img
    H, W = img.shape[:2]
    layer = np.zeros((H, W), np.float32)
    r = int(EASE["out"](p_local) * math.hypot(W, H) * 0.6)
    cv2.circle(layer, (W // 2, H // 2), max(1, r), 1.0, max(2, int(W * 0.02 * (1 - p_local))), cv2.LINE_AA)
    glow = cv2.GaussianBlur(layer, (0, 0), W / 90)
    col = np.array(_hex_to_bgr(color), np.float32)
    return np.clip(img + (layer + glow * 2)[..., None] * col * (1 - p_local), 0, 1)


def impact_frame(img) -> np.ndarray:
    """Classic anime impact frame: inverted, crushed to high-contrast duotone."""
    g = img.mean(axis=2, keepdims=True)
    g = 1 - np.clip((g - 0.35) * 3.0 + 0.5, 0, 1)
    return np.concatenate([g * 0.15, g * 0.1, g], axis=2)  # red/black duotone


def energy_aura(img, seed: int, i: int, color="#ffcc33") -> np.ndarray:
    """Pulsing light around the bright subject (hero power-up)."""
    H, W = img.shape[:2]
    lum = img.mean(axis=2)
    mask = (lum > np.percentile(lum, 80)).astype(np.float32)
    k = max(3, (W // 25) | 1)
    halo = cv2.GaussianBlur(mask, (k, k), 0)
    pulse = 0.6 + 0.4 * math.sin(i * 0.5 + seed)
    col = np.array(_hex_to_bgr(color), np.float32)
    return np.clip(img + halo[..., None] * col * 0.5 * pulse, 0, 1)


# --------------------------------------------------------------------------- text

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


@lru_cache(maxsize=16)
def font(size: int, path: str | None = None):
    for p in ([path] if path else []) + FONT_CANDIDATES:
        if p and Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def render_text_rgba(text: str, W: int, H: int, style: str = "subtitle", color="#ffffff",
                     font_path: str | None = None) -> np.ndarray:
    """Pre-render a text layer (H, W, 4) float32 with outline/shadow."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if style == "title":
        size, y_anchor, stroke = int(H * 0.13), 0.5, max(3, H // 90)
    elif style == "logo":
        size, y_anchor, stroke = int(H * 0.16), 0.42, max(4, H // 70)
    elif style == "label":
        size, y_anchor, stroke = int(H * 0.032), 0.07, max(1, H // 300)
    elif style == "tagline":
        size, y_anchor, stroke = int(H * 0.055), 0.82, max(2, H // 160)
    else:  # subtitle
        size, y_anchor, stroke = int(H * 0.052), 0.88, max(2, H // 180)
    f = font(size, font_path)
    lines = _wrap(d, text, f, int(W * 0.86))
    lh = int(size * 1.25)
    total = lh * len(lines)
    y = int(H * y_anchor - total / 2)
    fill = tuple(int(color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) + (255,)
    for ln in lines:
        tw = d.textlength(ln, font=f)
        d.text(((W - tw) / 2, y), ln, font=f, fill=fill, stroke_width=stroke, stroke_fill=(10, 8, 12, 255))
        y += lh
    arr = np.asarray(img).astype(np.float32) / 255.0
    return arr[..., [2, 1, 0, 3]]  # RGBA -> BGRA


def _wrap(d, text, f, max_w):
    out = []
    for para in text.split("\n"):
        cur = ""
        for ch in (para.split(" ") if " " in para else list(para)):
            sep = " " if " " in para and cur else ""
            trial = cur + sep + ch
            if d.textlength(trial, font=f) > max_w and cur:
                out.append(cur)
                cur = ch
            else:
                cur = trial
        out.append(cur)
    return out


def overlay_rgba(img, layer, alpha=1.0, scale=1.0):
    if scale != 1.0:
        H, W = img.shape[:2]
        M = cv2.getRotationMatrix2D((W / 2, H / 2), 0, scale)
        layer = cv2.warpAffine(layer, M, (W, H), flags=cv2.INTER_LINEAR)
    a = layer[..., 3:4] * alpha
    return img * (1 - a) + layer[..., :3] * a


def overlay_image(img, logo_bgra: np.ndarray, alpha: float, scale: float = 1.0, y_anchor: float = 0.42):
    """Centre a logo image (BGRA float) on the frame."""
    H, W = img.shape[:2]
    lh, lw = logo_bgra.shape[:2]
    s = min(W * 0.55 / lw, H * 0.45 / lh) * scale
    lg = cv2.resize(logo_bgra, (max(1, int(lw * s)), max(1, int(lh * s))), interpolation=cv2.INTER_AREA)
    h, w = lg.shape[:2]
    x0, y0 = (W - w) // 2, int(H * y_anchor - h / 2)
    x1, y1 = max(0, x0), max(0, y0)
    x2, y2 = min(W, x0 + w), min(H, y0 + h)
    if x2 <= x1 or y2 <= y1:
        return img
    crop = lg[y1 - y0:y2 - y0, x1 - x0:x2 - x0]
    a = crop[..., 3:4] * alpha
    img[y1:y2, x1:x2] = img[y1:y2, x1:x2] * (1 - a) + crop[..., :3] * a
    return img


# --------------------------------------------------------------------------- placeholder art

MOOD_COLORS = {
    "inferno": ("#14060a", "#7a0d16", "#ff2f3c"),
    "gold": ("#2a1606", "#a8640c", "#ffd66b"),
    "dusk": ("#1a1030", "#8a3d4a", "#ffb36b"),
    "night": ("#05070f", "#13284a", "#5aa9ff"),
    "dream": ("#2d2a4a", "#a4a0d8", "#fff3c4"),
    "none": ("#101014", "#3a3d48", "#c8cad4"),
}


def placeholder_art(W: int, H: int, grade_name: str, label: str, seed: int) -> np.ndarray:
    """Painterly cloud gradient used when a shot has no image yet (animatic mode)."""
    rng = np.random.default_rng(seed)
    c0, c1, c2 = (np.array(_hex_to_bgr(c), np.float32) for c in MOOD_COLORS.get(grade_name, MOOD_COLORS["none"]))
    W2, H2 = int(W * 1.3), int(H * 1.3)
    noise = np.zeros((H2, W2), np.float32)
    for octave, amp in [(4, 0.5), (8, 0.25), (16, 0.15), (32, 0.1)]:
        n = rng.random((octave * H2 // W2 + 2, octave + 2)).astype(np.float32)
        noise += cv2.resize(n, (W2, H2), interpolation=cv2.INTER_CUBIC) * amp
    noise = np.clip((noise - noise.min()) / (np.ptp(noise) + 1e-6), 0, 1)
    yy = np.linspace(0, 1, H2, dtype=np.float32)[:, None]
    t = np.clip(noise * 0.7 + (1 - yy) * 0.5, 0, 1)[..., None]
    img = np.where(t < 0.5, c0 + (c1 - c0) * (t / 0.5), c1 + (c2 - c1) * ((t - 0.5) / 0.5))
    # horizon silhouette (city) for scale
    sky_line = int(H2 * 0.78)
    xs = 0
    while xs < W2:
        bw = int(rng.uniform(0.02, 0.06) * W2)
        bh = int(rng.uniform(0.03, 0.12) * H2)
        cv2.rectangle(img, (xs, sky_line - bh), (xs + bw, H2), c0.tolist(), -1)
        xs += bw
    img = np.clip(img, 0, 1).astype(np.float32)
    if label:
        txt = render_text_rgba("[placeholder] " + label[:150], W2, H2, "label", "#ffffff")
        img = overlay_rgba(img, txt, 0.6)
    return img


# --------------------------------------------------------------------------- cinematic (live-action) tools


@lru_cache(maxsize=4)
def _rain_field(W: int, H: int, seed: int, n: int):
    rng = np.random.default_rng(seed)
    return (rng.uniform(-0.1 * W, 1.1 * W, n), rng.uniform(0, H, n), rng.uniform(0.6, 1.0, n),
            rng.uniform(0.02, 0.05, n) * H, rng.uniform(0.15, 0.45, n))


def rain(img, i: int, fps: float, strength: float = 1.0, seed: int = 3) -> np.ndarray:
    """Falling rain streaks (two depth layers) with a faint cool haze."""
    H, W = img.shape[:2]
    n = int(420 * strength * W / 1280)
    xs, ys, sp, ln, al = _rain_field(W, H, seed, max(40, n))
    t = i / fps
    layer = np.zeros((H, W), np.float32)
    dx = 0.18
    for k in range(len(xs)):
        y = (ys[k] + sp[k] * H * 2.2 * t) % (H + ln[k]) - ln[k]
        x = xs[k] + dx * (y - ys[k]) * 0.2
        cv2.line(layer, (int(x), int(y)), (int(x + dx * ln[k]), int(y + ln[k])), float(al[k]), 1, cv2.LINE_AA)
    layer = cv2.GaussianBlur(layer, (3, 3), 0)
    haze = np.array([0.06, 0.05, 0.04], np.float32) * strength
    return np.clip(img * (1 - 0.06 * strength) + haze + layer[..., None] * np.array([0.85, 0.85, 0.8], np.float32), 0, 1)


def light_leak(img, i: int, fps: float, color="#ffb35c", strength: float = 0.35) -> np.ndarray:
    H, W = img.shape[:2]
    t = i / fps
    cx = W * (0.15 + 0.7 * (0.5 + 0.5 * math.sin(t * 0.35)))
    cy = H * (0.2 + 0.2 * math.sin(t * 0.23))
    small = np.zeros((H // 8, W // 8), np.float32)
    cv2.circle(small, (int(cx / 8), int(cy / 8)), int(W / 8 * 0.35), 1.0, -1)
    small = cv2.GaussianBlur(small, (0, 0), W / 8 * 0.18)
    leak = cv2.resize(small, (W, H))[..., None] * np.array(_hex_to_bgr(color), np.float32)
    return np.clip(img + leak * strength, 0, 1)


def letterbox(img, ratio: float = 2.39) -> np.ndarray:
    H, W = img.shape[:2]
    target_h = int(W / ratio)
    if target_h >= H:
        return img
    bar = (H - target_h) // 2
    img[:bar] = 0
    img[H - bar:] = 0
    return img


def cinema_placeholder(W: int, H: int, grade_name: str, header: str, desc: str, seed: int,
                       flag: str | None = None, accent: str = "#ffc633") -> np.ndarray:
    """Storyboard frame for a live-action shot: lit gradient, bokeh, shot description."""
    from . import text as tx

    rng = np.random.default_rng(seed)
    pal = {"night_rain": ("#05080d", "#0f2230", "#3d6e86"), "warm": ("#140b05", "#4a2a12", "#e3a35c"),
           "cinema": ("#0a0b0e", "#23262e", "#7d8796")}.get(grade_name, ("#0a0b0e", "#23262e", "#7d8796"))
    c0, c1, c2 = (np.array(_hex_to_bgr(c), np.float32) for c in pal)
    W2, H2 = int(W * 1.2), int(H * 1.2)
    yy, xx = np.mgrid[0:H2, 0:W2].astype(np.float32)
    d = np.sqrt(((xx - W2 * 0.5) / W2) ** 2 + ((yy - H2 * 0.45) / H2) ** 2)
    t = np.clip(1 - d * 1.6, 0, 1)[..., None]
    img = c0 + (c1 - c0) * t
    bok = np.zeros((H2, W2), np.float32)
    for _ in range(26):
        r = int(rng.uniform(0.015, 0.06) * W2)
        cv2.circle(bok, (int(rng.uniform(0, W2)), int(rng.uniform(0, H2 * 0.85))), r, float(rng.uniform(0.25, 0.8)), -1, cv2.LINE_AA)
    bok = cv2.GaussianBlur(bok, (0, 0), W2 / 220)
    img = np.clip(img + bok[..., None] * c2 * 0.55, 0, 1).astype(np.float32)
    x0 = int(W2 * 0.1)
    hdr = tx.layout_text(header, int(H * 0.03), W2, tx.hex_rgb(accent))
    for s in hdr.sprites:
        tx.blit(img, s.rgba, x0 + s.x, int(H2 * 0.27) + s.line * hdr.line_height)
    body = tx.layout_text(desc, int(H * 0.052), int(W2 * 0.68), (235, 236, 240), display=True, max_lines=4)
    y = int(H2 * 0.27) + hdr.height + int(H * 0.012)
    for s in body.sprites:
        tx.blit(img, s.rgba, x0 + s.x, y + s.line * body.line_height, 0.95)
    if flag:
        fl = tx.layout_text(flag, int(H * 0.026), int(W2 * 0.8), (20, 16, 8))
        fy = y + body.height + int(H * 0.025)
        tx.rounded_rect(img, x0 - 10, fy, x0 + fl.width + 14, fy + fl.line_height, fl.line_height // 3,
                        _hex_to_bgr(accent), 0.95)
        for s in fl.sprites:
            tx.blit(img, s.rgba, x0 + 2 + s.x, fy + (fl.line_height - s.height) // 2)
    return img
