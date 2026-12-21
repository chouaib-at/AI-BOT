"""Dub a video into another language (e.g. Japanese anime -> Arabic voice acting).

For every caption cue: synthesize the line with the speaker's voice (ElevenLabs,
word timestamps), time-fit it into the original speech slot, and duck the
original audio underneath so music and SFX stay. Returns the new audio track and
cues whose word timings match the new voices (perfect caption sync).
"""
from __future__ import annotations

import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

from . import audio
from . import text as tx
from .media import decode_audio_stereo

SR = audio.SR


def _atempo(clip: np.ndarray, factor: float) -> np.ndarray:
    """Time-stretch (pitch preserved) with ffmpeg atempo; factor > 1 = faster."""
    if abs(factor - 1) < 0.02:
        return clip
    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d) / "a.wav", Path(d) / "b.wav"
        _write_wav(src, clip)
        chain = []
        f = factor
        while f > 2.0:
            chain.append("atempo=2.0")
            f /= 2.0
        while f < 0.5:
            chain.append("atempo=0.5")
            f /= 0.5
        chain.append(f"atempo={f:.4f}")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af", ",".join(chain), str(dst)], check=True)
        return decode_audio_stereo(str(dst), SR)


def _write_wav(path, x: np.ndarray):
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def dub(video: str, cues: list[dict], out_wav: str, cast: dict | None = None, model: str = "eleven_multilingual_v2",
        duck_db: float = -16.0, max_speedup: float = 1.3, voice_gain: float = 1.0, log=print) -> list[dict]:
    from .director import DEFAULT_CAST

    cast = {**{k: dict(v) for k, v in DEFAULT_CAST.items()}, **(cast or {})}
    orig = decode_audio_stereo(video, SR)
    n = len(orig)
    voice = np.zeros((n + SR * 5, 2), np.float32)
    new_cues = []
    starts = [float(c["start"]) for c in cues] + [n / SR]
    for i, c in enumerate(cues):
        text = tx.strip_markup(c["text"]).replace("\\N", " ").replace("\n", " ").strip()
        if not text:
            new_cues.append(c)
            continue
        role = c.get("speaker") or "narrator"
        cv = cast.get(role, cast["narrator"])
        clip, words = audio.tts_timed(text, cv.get("voice_id", audio.DEFAULT_VOICES["narrator"]), model=model,
                                      style=cv.get("style", 0.5), stability=cv.get("stability", 0.4))
        if clip is None:
            log(f"[dub] no voice for line {i + 1}, keeping original")
            new_cues.append(c)
            continue
        # trim leading/trailing silence
        env = np.abs(clip).max(axis=1)
        nz = np.where(env > 0.01)[0]
        lead = nz[0] if len(nz) else 0
        clip = clip[lead:(nz[-1] + 1 if len(nz) else len(clip))]
        lead_s = lead / SR
        slot = max(0.4, min(starts[i + 1] - 0.08, float(c["end"]) + 0.6) - float(c["start"]))
        dur = len(clip) / SR
        factor = min(max_speedup, dur / slot) if dur > slot else 1.0
        if factor > 1.0:
            clip = _atempo(clip, factor)
        at = float(c["start"])
        a = int(at * SR)
        voice[a:a + len(clip)] += clip * voice_gain
        nc = dict(c)
        nc["end"] = max(float(c["end"]), at + len(clip) / SR + 0.15)
        if words:
            nc["words"] = [{"start": at + max(0.0, (w["start"] - lead_s)) / factor,
                            "end": at + max(0.0, (w["end"] - lead_s)) / factor} for w in words]
        new_cues.append(nc)
        log(f"[dub] {i + 1}/{len(cues)} {role}: {text[:40]}  ({dur:.1f}s -> slot {slot:.1f}s, x{factor:.2f})")
    voice = voice[:n]
    # duck the original under the new voices (smooth sidechain)
    env = np.abs(voice).max(axis=1)
    k = int(0.3 * SR)
    env = np.convolve((env > 0.005).astype(np.float32), np.ones(k, np.float32) / k, mode="same")
    # also duck during the original speech slots so the old voices disappear
    slots = np.zeros(n, np.float32)
    for c in cues:
        slots[int(float(c["start"]) * SR):int((float(c["end"]) + 0.1) * SR)] = 1
    slots = np.convolve(slots, np.ones(k, np.float32) / k, mode="same")
    duck = 1 - (1 - 10 ** (duck_db / 20)) * np.clip(np.maximum(env, slots), 0, 1)
    mix = orig * duck[:, None] + voice
    mix = np.tanh(mix * 1.05) * 0.97
    _write_wav(out_wav, mix)
    return new_cues
