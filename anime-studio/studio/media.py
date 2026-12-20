"""Thin ffmpeg / ffprobe wrappers shared by the analyzer and the renderer."""
from __future__ import annotations

import json
import subprocess

import numpy as np


def ffprobe(path: str) -> dict:
    raw = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path],
        check=True, capture_output=True, text=True,
    ).stdout
    info = json.loads(raw)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    fps = 0.0
    if v.get("r_frame_rate") and v["r_frame_rate"] != "0/0":
        n, d = v["r_frame_rate"].split("/")
        fps = float(n) / float(d)
    return {
        "duration": float(info["format"].get("duration", 0)),
        "width": int(v.get("width", 0)), "height": int(v.get("height", 0)), "fps": fps,
        "vcodec": v.get("codec_name"), "has_audio": a is not None,
        "acodec": a.get("codec_name") if a else None,
        "sample_rate": int(a["sample_rate"]) if a else None,
        "bitrate": int(info["format"].get("bit_rate", 0) or 0),
    }


def decode_audio_mono(path: str, sr: int = 16000) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
        check=True, capture_output=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def decode_audio_stereo(path: str, sr: int = 44100) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "2", "-ar", str(sr), "-f", "s16le", "-"],
        check=True, capture_output=True,
    ).stdout
    return (np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0).reshape(-1, 2)
