"""Audio for the generator: character voices (ElevenLabs TTS), synthesized
anime SFX, a procedural epic score, and a ducked final mix. Pure numpy."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
import requests

from .media import decode_audio_stereo

SR = 44100
CACHE = Path(os.environ.get("ANIME_STUDIO_CACHE", Path.home() / ".cache" / "anime-studio"))

# Premade ElevenLabs voices that work with eleven_multilingual_v2 (Japanese, Arabic, French, ...)
DEFAULT_VOICES = {
    "villain": "N2lVS1w4EtoT3dr4eOWO",   # Callum - intense, gravelly
    "hero": "IKne3meq5aSn9XLyUdCD",      # Charlie - energetic
    "civilian": "onwK4e9ZLuTAKqWW03F9",  # Daniel
    "narrator": "JBFqnCBsd6RMkjVDRZzb",  # George - warm narrator
    "female": "EXAVITQu4vr4xnSDxMaL",    # Sarah
}


# --------------------------------------------------------------------------- TTS


def tts(text: str, voice_id: str, model: str = "eleven_multilingual_v2", style: float = 0.45,
        stability: float = 0.4) -> np.ndarray | None:
    """Return stereo float32 @44.1k, or None if ElevenLabs is unreachable."""
    key = hashlib.sha1(json.dumps([text, voice_id, model, style, stability]).encode()).hexdigest()
    CACHE.mkdir(parents=True, exist_ok=True)
    mp3 = CACHE / f"tts_{key}.mp3"
    if not mp3.exists():
        headers = {"Content-Type": "application/json", "Accept": "audio/mpeg"}
        if os.environ.get("ELEVENLABS_API_KEY"):
            headers["xi-api-key"] = os.environ["ELEVENLABS_API_KEY"]
        try:
            r = requests.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=mp3_44100_128",
                headers=headers, timeout=60,
                json={"text": text, "model_id": model,
                      "voice_settings": {"stability": stability, "similarity_boost": 0.8, "style": style,
                                         "use_speaker_boost": True}},
            )
        except requests.RequestException as e:
            print(f"[tts] network error: {e}")
            return None
        if r.status_code == 404 and voice_id != DEFAULT_VOICES["narrator"]:
            print(f"[tts] voice {voice_id} not available on this account, using narrator voice")
            return tts(text, DEFAULT_VOICES["narrator"], model, style, stability)
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("audio"):
            print(f"[tts] ElevenLabs {r.status_code}: {r.text[:200]}")
            return None
        mp3.write_bytes(r.content)
    return decode_audio_stereo(str(mp3), SR)


def _el_headers():
    h = {"Content-Type": "application/json"}
    if os.environ.get("ELEVENLABS_API_KEY"):
        h["xi-api-key"] = os.environ["ELEVENLABS_API_KEY"]
    return h


def words_from_alignment(text: str, al: dict) -> list[dict]:
    """Character alignment -> per-word (start, end) in seconds, words split on whitespace."""
    chars = al.get("characters") or []
    st = al.get("character_start_times_seconds") or []
    en = al.get("character_end_times_seconds") or []
    words, cur_s, cur_e, buf = [], None, None, ""
    for ch, a, b in zip(chars, st, en):
        if ch.isspace():
            if buf:
                words.append({"word": buf, "start": cur_s, "end": cur_e})
            buf, cur_s = "", None
            continue
        if cur_s is None:
            cur_s = a
        cur_e = b
        buf += ch
    if buf:
        words.append({"word": buf, "start": cur_s, "end": cur_e})
    return words


def tts_timed(text: str, voice_id: str, model: str = "eleven_multilingual_v2", style: float = 0.45,
              stability: float = 0.4) -> tuple[np.ndarray | None, list[dict] | None]:
    """TTS with word timestamps (ElevenLabs /with-timestamps). Falls back to plain TTS."""
    import base64

    key = hashlib.sha1(json.dumps(["ts", text, voice_id, model, style, stability]).encode()).hexdigest()
    CACHE.mkdir(parents=True, exist_ok=True)
    mp3, meta = CACHE / f"tts_{key}.mp3", CACHE / f"tts_{key}.json"
    if not (mp3.exists() and meta.exists()):
        body = {"text": text, "model_id": model,
                "voice_settings": {"stability": stability, "similarity_boost": 0.8, "style": style,
                                   "use_speaker_boost": True}}
        try:
            r = requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps"
                              "?output_format=mp3_44100_128", headers=_el_headers(), json=body, timeout=90)
        except requests.RequestException as e:
            print(f"[tts] network error: {e}")
            return None, None
        if r.status_code == 404 and voice_id != DEFAULT_VOICES["narrator"]:
            print(f"[tts] voice {voice_id} not available, using narrator voice")
            return tts_timed(text, DEFAULT_VOICES["narrator"], model, style, stability)
        if r.status_code != 200:
            print(f"[tts] ElevenLabs {r.status_code}: {r.text[:160]} — retrying without timestamps")
            return tts(text, voice_id, model, style, stability), None
        d = r.json()
        mp3.write_bytes(base64.b64decode(d["audio_base64"]))
        meta.write_text(json.dumps(d.get("alignment") or {}))
    al = json.loads(meta.read_text())
    return decode_audio_stereo(str(mp3), SR), words_from_alignment(text, al)


# --------------------------------------------------------------------------- DSP helpers


def _bandpass(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x)).astype(np.float32)


def _env(n: int, attack: float, release: float, curve: float = 3.0) -> np.ndarray:
    a = max(1, int(attack * SR))
    e = np.ones(n, np.float32)
    e[:a] = np.linspace(0, 1, a)
    rel = np.linspace(0, 1, n - a, dtype=np.float32)
    e[a:] = (1 - rel) ** (curve * release)
    return e


def _norm(x, peak=0.9):
    m = np.max(np.abs(x)) + 1e-9
    return (x / m * peak).astype(np.float32)


def _stereo(x, width=0.0, seed=0):
    if width <= 0:
        return np.stack([x, x], axis=1)
    d = int(SR * 0.012 * width)
    r = np.concatenate([np.zeros(d, np.float32), x[:-d]]) if d else x
    return np.stack([x, r], axis=1)


# --------------------------------------------------------------------------- SFX synthesis

def sfx(kind: str, dur: float | None = None, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    kind = kind.lower()
    if kind == "whoosh":
        n = int((dur or 0.7) * SR)
        noise = rng.standard_normal(n).astype(np.float32)
        # sweep band upward by stitching a few band-passed chunks
        out = np.zeros(n, np.float32)
        steps = 8
        for k in range(steps):
            lo = 300 * (1.5 ** k)
            band = _bandpass(noise, lo, lo * 2.2)
            w = np.exp(-((np.linspace(0, 1, n) - k / steps) ** 2) / 0.02)
            out += band * w
        return _stereo(_norm(out * _env(n, 0.35, 0.5)) * 0.8, 1)
    if kind in ("impact", "punch"):
        n = int((dur or 0.9) * SR)
        t = np.arange(n) / SR
        thump = np.sin(2 * np.pi * (110 * np.exp(-t * 12) + 38) * t)
        crack = _bandpass(rng.standard_normal(n).astype(np.float32), 1500, 9000) * np.exp(-t * 35)
        x = thump * np.exp(-t * 5) + crack * 0.6
        return _stereo(_norm(np.tanh(x * 2.5)), 0.5)
    if kind in ("boom", "explosion"):
        n = int((dur or 2.5) * SR)
        t = np.arange(n) / SR
        rumble = _bandpass(rng.standard_normal(n).astype(np.float32), 20, 400)
        sub = np.sin(2 * np.pi * (60 * np.exp(-t * 3) + 28) * t)
        x = (_norm(rumble) * 0.8 + sub) * np.exp(-t * 1.6)
        x[: int(0.02 * SR)] *= np.linspace(0, 1, int(0.02 * SR))
        return _stereo(_norm(np.tanh(x * 2)), 1)
    if kind == "thunder":
        n = int((dur or 3.0) * SR)
        t = np.arange(n) / SR
        crackle = _bandpass(rng.standard_normal(n).astype(np.float32), 800, 7000) * np.exp(-t * 6)
        crackle *= (rng.random(n) > 0.6)
        rumble = _bandpass(rng.standard_normal(n).astype(np.float32), 25, 250) * np.exp(-t * 1.0)
        return _stereo(_norm(_norm(crackle) * 0.7 + _norm(rumble)), 1)
    if kind == "riser":
        n = int((dur or 2.0) * SR)
        t = np.arange(n) / SR
        f = 120 * (12 ** (t / t[-1]))
        tone = np.sin(2 * np.pi * np.cumsum(f) / SR)
        hiss = _bandpass(rng.standard_normal(n).astype(np.float32), 2000, 12000)
        e = (t / t[-1]) ** 2
        return _stereo(_norm((tone * 0.6 + _norm(hiss) * 0.4) * e), 1)
    if kind in ("shimmer", "power_up", "sparkle"):
        n = int((dur or 2.0) * SR)
        t = np.arange(n) / SR
        x = sum(np.sin(2 * np.pi * f * t + rng.uniform(0, 6)) * rng.uniform(0.3, 1)
                for f in (880, 1320, 1760, 2217, 2637, 3520))
        x = x * (0.6 + 0.4 * np.sin(2 * np.pi * 7 * t)) * _env(n, 0.3, 0.4)
        return _stereo(_norm(x) * 0.6, 1)
    if kind in ("beam", "laser"):
        n = int((dur or 1.5) * SR)
        t = np.arange(n) / SR
        x = np.sign(np.sin(2 * np.pi * (220 + 30 * np.sin(2 * np.pi * 9 * t)) * t)) * 0.4
        x += _bandpass(rng.standard_normal(n).astype(np.float32), 400, 5000) * 0.6
        return _stereo(_norm(_bandpass(x.astype(np.float32), 80, 6000) * _env(n, 0.05, 0.4)), 0.5)
    if kind == "glass":
        n = int((dur or 1.2) * SR)
        t = np.arange(n) / SR
        x = sum(np.sin(2 * np.pi * rng.uniform(2500, 7000) * t) * np.exp(-t * rng.uniform(4, 12)) for _ in range(14))
        x += _bandpass(rng.standard_normal(n).astype(np.float32), 3000, 12000) * np.exp(-t * 20)
        return _stereo(_norm(x) * 0.7, 1)
    raise ValueError(f"unknown sfx '{kind}'")


# --------------------------------------------------------------------------- procedural score


def _taiko(seed=0, big=False):
    n = int(0.6 * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    body = np.sin(2 * np.pi * (95 if big else 140) * np.exp(-t * 4) * t) * np.exp(-t * (6 if big else 10))
    skin = _bandpass(rng.standard_normal(n).astype(np.float32), 200, 2000) * np.exp(-t * 40) * 0.4
    return _norm(body + skin)


def score(duration: float, intensity: list[tuple[float, float, float]], bpm: float = 96,
          key_hz: float = 55.0, seed: int = 1) -> np.ndarray:
    """intensity: list of (start, end, level 0..1). Returns stereo float32."""
    n = int(duration * SR)
    t = np.arange(n) / SR
    level = np.zeros(n, np.float32)
    for a, b, lv in intensity:
        level[int(a * SR):int(b * SR)] = lv
    # smooth level changes (~0.4s)
    k = int(0.4 * SR)
    level = np.convolve(level, np.ones(k, np.float32) / k, mode="same")

    # minor drone: root, fifth, minor third, octave; slow swells
    drone = np.zeros(n, np.float32)
    for mult, amp in [(1, 1.0), (1.5, 0.5), (1.189, 0.35), (2, 0.4), (3, 0.15)]:
        for det in (-0.6, 0.6):
            ph = 2 * np.pi * (key_hz * mult + det) * t
            drone += (np.sin(ph) + 0.3 * np.sin(2 * ph)) * amp
    drone = _bandpass(drone, 30, 1200) * (0.5 + 0.5 * np.sin(2 * np.pi * t / 8)) * 0.6

    # taiko pattern, density follows intensity
    drums = np.zeros(n, np.float32)
    beat = 60 / bpm
    small, big = _taiko(seed), _taiko(seed + 1, big=True)
    pattern = [1, 0, 0.6, 0, 1, 0.5, 0.6, 0.4]  # per 8th note
    i = 0
    while i * beat / 2 < duration:
        pos = int(i * beat / 2 * SR)
        lv = float(level[min(pos, n - 1)])
        hit = pattern[i % 8]
        if hit and lv > 0.15 and (lv > 0.55 or i % 2 == 0):
            s = big if i % 8 == 0 else small
            end = min(n, pos + len(s))
            drums[pos:end] += s[: end - pos] * hit * lv
        i += 1
    # high strings ostinato on intense parts
    strings = np.zeros(n, np.float32)
    notes = [4, 3, 4, 2.378, 4, 3, 4, 2.67]
    step = beat / 4
    j = 0
    while j * step < duration:
        a = int(j * step * SR)
        b = min(n, a + int(step * SR))
        lv = float(level[min(a, n - 1)])
        if lv > 0.6:
            tt = np.arange(b - a) / SR
            f = key_hz * 4 * notes[j % 8]
            strings[a:b] += (2 * ((f * tt) % 1) - 1) * np.exp(-tt * 8) * 0.25 * lv
        j += 1
    strings = _bandpass(strings, 200, 5000)
    mix = drone * (0.35 + 0.4 * level) + drums * 0.9 + strings
    return _stereo(_norm(mix, 0.8), 1)


# --------------------------------------------------------------------------- mixing


class Mixer:
    def __init__(self, duration: float):
        self.n = int(duration * SR) + SR
        self.bus = {"voice": np.zeros((self.n, 2), np.float32), "sfx": np.zeros((self.n, 2), np.float32),
                    "music": np.zeros((self.n, 2), np.float32)}

    def add(self, bus: str, clip: np.ndarray, at: float, gain: float = 1.0):
        a = int(max(0.0, at) * SR)
        if a >= self.n:
            return
        b = min(self.n, a + len(clip))
        self.bus[bus][a:b] += clip[: b - a] * gain

    def render(self, path: str, duration: float, duck_db: float = -10):
        v, s, m = self.bus["voice"], self.bus["sfx"], self.bus["music"]
        # sidechain duck the music + sfx under dialogue
        env = np.abs(v).max(axis=1)
        k = int(0.25 * SR)
        env = np.convolve(env, np.ones(k, np.float32) / k, mode="same")
        duck = 1 - (1 - 10 ** (duck_db / 20)) * np.clip(env * 8, 0, 1)
        mix = v * 1.0 + s * 0.7 * (0.5 + 0.5 * duck[:, None]) + m * 0.55 * duck[:, None]
        mix = np.tanh(mix * 1.1) * 0.95  # soft limiter
        n = int(duration * SR)
        mix = mix[:n]
        fade = int(0.5 * SR)
        if len(mix) > fade:
            mix[-fade:] *= np.linspace(1, 0, fade)[:, None]
        pcm = (np.clip(mix, -1, 1) * 32767).astype(np.int16)
        with wave.open(path, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(pcm.tobytes())


def load_music(path: str) -> np.ndarray:
    return decode_audio_stereo(path, SR)
