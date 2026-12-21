"""Video in -> reframed, captioned, branded video out (keeps the original audio)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np

from .captions import CaptionTrack, OverlayTrack
from .media import ffprobe

FORMATS = {
    "source": None,
    "16:9": (1280, 720), "16:9_1080": (1920, 1080),
    "9:16": (720, 1280), "9:16_1080": (1080, 1920),
    "1:1": (1080, 1080), "4:5": (1080, 1350),
}

EXPORT_PRESETS = {
    "tiktok": {"format": "9:16_1080", "crf": 20, "label": "TikTok / Reels / Shorts"},
    "instagram_feed": {"format": "4:5", "crf": 20, "label": "Instagram feed"},
    "youtube": {"format": "16:9_1080", "crf": 19, "label": "YouTube"},
    "square": {"format": "1:1", "crf": 20, "label": "Square post"},
    "original": {"format": "source", "crf": 18, "label": "Original size"},
}


def target_size(fmt: str, src_w: int, src_h: int) -> tuple[int, int]:
    if fmt in (None, "", "source"):
        # upscale small sources to at least 720p for crisp captions
        sc = max(1.0, 720 / min(src_w, src_h))
        return int(src_w * sc) // 2 * 2, int(src_h * sc) // 2 * 2
    return FORMATS[fmt]


def default_caption_y(src_w: int, src_h: int, W: int, H: int, mode: str = "fit_blur") -> float | None:
    """Vertical/square exports of wide video: put captions just under the picture band."""
    if H <= W * 1.05 and not (H >= W and src_w > src_h):
        return None
    if mode == "crop" or (src_h >= src_w and H > W):
        return 0.72  # full-bleed vertical: stay above the TikTok/Reels UI
    band_h = min(W / src_w, H / src_h) * src_h
    bottom = (H + band_h) / 2 / H
    return round(min(0.86, bottom + 0.075), 3)


def reframe(frame: np.ndarray, W: int, H: int, mode: str = "fit_blur", focus_x: float = 0.5) -> np.ndarray:
    h, w = frame.shape[:2]
    if (w, h) == (W, H):
        return frame
    if mode == "crop" or abs(w / h - W / H) < 0.02:
        s = max(W / w, H / h)
        nw, nh = int(round(w * s)), int(round(h * s))
        r = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LANCZOS4 if s > 1 else cv2.INTER_AREA)
        x = int((nw - W) * focus_x)
        y = (nh - H) // 2
        return r[y:y + H, x:x + W]
    # fit inside + blurred, darkened cover as background
    s_cover = max(W / w, H / h)
    bg = cv2.resize(frame, (int(w * s_cover) + 2, int(h * s_cover) + 2), interpolation=cv2.INTER_AREA)
    by, bx = (bg.shape[0] - H) // 2, (bg.shape[1] - W) // 2
    bg = bg[by:by + H, bx:bx + W]
    small = cv2.resize(bg, (W // 8, H // 8), interpolation=cv2.INTER_AREA)
    bg = cv2.resize(cv2.GaussianBlur(small, (0, 0), 3), (W, H), interpolation=cv2.INTER_LINEAR) * 0.55
    s_fit = min(W / w, H / h)
    nw, nh = int(round(w * s_fit)), int(round(h * s_fit))
    fg = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LANCZOS4 if s_fit > 1 else cv2.INTER_AREA)
    y, x = (H - nh) // 2, (W - nw) // 2
    bg[y:y + nh, x:x + nw] = fg
    return bg


def process_video(src: str, out: str, cues: list[dict], style: str = "pop", style_overrides: dict | None = None,
                  overlays: list[dict] | None = None, fmt: str = "source", reframe_mode: str = "fit_blur",
                  focus_x: float = 0.5, base: Path | None = None, crf: int = 18, caption_y: float | None = None,
                  audio_path: str | None = None, progress=lambda p: None) -> str:
    meta = ffprobe(src)
    fps = meta["fps"] or 24
    W, H = target_size(fmt, meta["width"], meta["height"])
    ov = dict(style_overrides or {})
    if caption_y is not None:
        ov["y"] = caption_y
    dy = default_caption_y(meta["width"], meta["height"], W, H, reframe_mode)
    if dy and "y" not in ov:
        ov["y"] = dy
    caps = CaptionTrack(cues, W, H, style, ov)
    ovl = OverlayTrack(overlays or [], W, H, base, meta["duration"])
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", src, "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                           stdout=subprocess.PIPE)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", f"{fps:g}",
           "-i", "-"]
    if audio_path or meta["has_audio"]:
        cmd += ["-i", audio_path or src, "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-crf", str(crf), "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-shortest", out]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    sw, sh = meta["width"], meta["height"]
    fsz = sw * sh * 3
    total = max(1, int(meta["duration"] * fps))
    i = 0
    try:
        while True:
            buf = dec.stdout.read(fsz)
            if len(buf) < fsz:
                break
            t = i / fps
            f = np.frombuffer(buf, np.uint8).reshape(sh, sw, 3)
            f = reframe(f, W, H, reframe_mode, focus_x).astype(np.float32) / 255
            ovl.draw(f, t)
            caps.draw(f, t)
            enc.stdin.write((np.clip(f, 0, 1) * 255).astype(np.uint8).tobytes())
            i += 1
            if i % 12 == 0:
                progress(min(0.99, i / total))
    finally:
        enc.stdin.close()
        enc.wait()
        dec.wait()
    if enc.returncode != 0:
        raise RuntimeError("encoding failed")
    progress(1.0)
    return out
