"""Production brief -> live-action cinematic storyboard.

Each scene keeps the exact time range of the brief. Its VISUAL description is
split into shots (one storyboard frame each, ready to be replaced by real
footage); dialogue and voice-over are placed on an absolute timeline, spoken in
the brief's language with subtitles in another; the mood of each scene drives
the colour grade, rain/light FX, the emotional score and ambience sounds.
"""
from __future__ import annotations

import re

from . import brief as bf
from .director import DEFAULT_BRAND, LOCATIONS

VOICES = {  # ElevenLabs premade voices (multilingual; speak Japanese, Arabic, French, ...)
    "female": {"voice_id": "EXAVITQu4vr4xnSDxMaL", "style": 0.35, "stability": 0.5},
    "civilian": {"voice_id": "onwK4e9ZLuTAKqWW03F9", "style": 0.3, "stability": 0.5},
    "narrator": {"voice_id": "JBFqnCBsd6RMkjVDRZzb", "style": 0.25, "stability": 0.6},
    "hero": {"voice_id": "IKne3meq5aSn9XLyUdCD", "style": 0.5, "stability": 0.4},
    "villain": {"voice_id": "N2lVS1w4EtoT3dr4eOWO", "style": 0.6, "stability": 0.35},
}

SCREEN_WORDS = ("interface", "screen", "laptop", "software", "pos", "website", "smartphone", "dashboard", "statistics", "app")


def _sentences(visual: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", visual.strip())
    return [p.strip() for p in parts if len(p.strip()) > 2]


def _mood(scene: dict, i: int, n: int) -> str:
    t = (scene["title"] + " " + scene["visual"]).lower()
    if "tense" in t or "problem" in t or "nothing" in t or "empty" in t or "worried" in t:
        return "tense"
    if "montage" in t or "connected" in t:
        return "uplift"
    if "solution" in t or "finds" in t or "available" in t:
        return "hope"
    if "emotional" in t or "smile" in t or "golden" in t:
        return "warm"
    if "reveal" in t or "logo" in t or i == n - 1:
        return "resolve"
    if "hook" in t or "night" in t or i == 0:
        return "mystery"
    return "hope"


def _grade(scene: dict) -> str:
    v = scene["visual"].lower()
    if "golden" in v or "warm" in v:
        return "warm"
    if "night" in v or "rain" in v:
        return "night_rain"
    return "cinema"


def _camera(sentence: str, k: int) -> dict:
    s = sentence.lower()
    if "pullback" in s or "pull back" in s or "exterior" in s:
        return {"move": "zoom_out", "amount": 0.12, "ease": "inout"}
    if "close-up" in s or "moves towards" in s or "eyes" in s:
        return {"move": "zoom_in", "amount": 0.12, "ease": "inout"}
    if "search" in s or "shelves" in s:
        return {"move": "pan_right", "amount": 0.08, "ease": "inout"}
    return {"move": ["zoom_in", "pan_left", "zoom_in", "pan_right"][k % 4], "amount": 0.06, "ease": "inout"}


def build(text: str, brand: dict | None = None, fmt: str = "16:9", subtitle_style: str = "pop",
          letterbox: bool = True, voice_model: str = "eleven_multilingual_v2") -> dict:
    b = {**DEFAULT_BRAND, **(brand or {})}
    br = bf.parse_brief(text)
    scenes = br["scenes"]
    W, H = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (1080, 1080), "16:9_1080": (1920, 1080)}.get(fmt, (1280, 720))
    shots, timeline, sfx, ambience, sections, overlays = [], [], [], [], [], []
    title = br["meta"].get("title", b["name"])
    continuity = br["meta"].get("continuity", "")
    fmt_desc = br["meta"].get("format", "live-action cinematic, photorealistic")
    for si, sc in enumerate(scenes):
        a, e = float(sc["start"]), float(sc["end"])
        dur = max(1.0, e - a)
        sents = _sentences(sc["visual"]) or [sc["title"]]
        is_last = si == len(scenes) - 1
        logo_tail = 2.4 if is_last else 0.0
        body_dur = dur - logo_tail
        n_shots = max(1, min(len(sents), round(body_dur / 2.4), 4))
        groups = [sents[round(k * len(sents) / n_shots):round((k + 1) * len(sents) / n_shots)] for k in range(n_shots)]
        grade = _grade(sc)
        mood = _mood(sc, si, len(scenes))
        sections.append((a, e, mood))
        rainy = "rain" in sc["visual"].lower() and "stopped" not in sc["visual"].lower()
        if rainy or (si > 0 and "rain" in scenes[0]["visual"].lower() and si <= 2):
            ambience.append({"type": "rain", "start": a, "end": e, "gain": 0.55 if rainy else 0.25})
        for k, g in enumerate(groups):
            desc = " ".join(g)
            is_screen = bool(re.search(r"\b(interface|screen|laptop|software|website|smartphone|dashboard|statistics|"
                                       r"records the sale|stock updates|online order)\b", desc.lower()))
            fx = []
            if rainy:
                fx.append({"type": "rain", "strength": 1.0 if "heavy" in sc["visual"].lower() else 0.6})
            if grade == "warm":
                fx.append({"type": "light_leak", "strength": 0.3})
            shots.append({
                "id": f"sc{sc['index']}_{k + 1}", "scene": sc["index"], "scene_title": sc["title"], "beat": mood,
                "duration": round(body_dur / n_shots, 3), "grade": grade, "camera": _camera(desc, k), "fx": fx,
                "transition": "fade" if si == 0 and k == 0 else ("crossfade" if k == 0 else "cut"),
                "label": f"SCENE {sc['index']} · {sc['title'].upper()} · SHOT {k + 1}/{n_shots}",
                "desc": desc,
                "flag": "INSERT REAL BISTRO POS SCREEN RECORDING" if is_screen else None,
                "prompt": f"{fmt_desc}. {desc} {continuity}".strip(),
                "placeholder": "cinema",
            })
        if is_last:
            shots.append({"id": "logo_card", "scene": sc["index"], "scene_title": "logo", "beat": "resolve",
                          "duration": logo_tail, "grade": "none", "camera": {"move": "zoom_in", "amount": 0.03},
                          "transition": "fade", "placeholder": "black", "fade_out": True,
                          "logo": {"image": b["logo"], "at": 0.2, "y": 0.45} if b.get("logo") else None,
                          "text": None if b.get("logo") else {"content": b["name"], "style": "logo", "color": "#ffffff", "at": 0.2}})
        # spoken lines on the absolute timeline
        t = a + 0.35
        for li, ln in enumerate(sc["lines"]):
            if not ln.get("text"):
                continue
            timeline.append({"at": round(t, 2), "who": ln["role"], "text": ln["text"],
                             "subtitle": ln.get("subtitle") or ln["text"], "lang": ln.get("lang"),
                             "scene_end": e, "kind": ln["kind"]})
            t += 0.1  # renderer pushes following lines after the voice ends
        for o in sc["onscreen"]:
            overlays.append({"type": "title", "text": o["text"], "start": a + 0.4, "end": e - logo_tail - 0.1,
                             "size": 0.052, "y": 0.64, "color": "#ffffff", "accent": b["accent"]})
        # sound design cues from the visual
        v = sc["visual"].lower()
        if "enters" in v:
            sfx.append({"type": "chime", "at": a + dur * 0.55, "gain": 0.6})
        if re.search(r"laptop|searches for .* by|records the sale|interface", v):
            sfx.append({"type": "typing", "at": a + dur * 0.55, "gain": 0.5})
        if "order appears" in v or "online order" in v:
            sfx.append({"type": "notification", "at": a + dur * 0.55, "gain": 0.7})
        if "reply" in v:
            sfx.append({"type": "notification", "at": a + dur * 0.6, "gain": 0.6})
        if "logo" in v:
            sfx.append({"type": "swell", "at": e - logo_tail - 1.6, "dur": 1.8, "gain": 0.5})
    loc = LOCATIONS.get(str(b.get("location", "")).lower())
    if loc and not any(o["type"] == "location" for o in overlays):
        overlays.append({"type": "location", "title": loc["ar"], "subtitle": loc["label"], "start": 0.8, "end": 4.6,
                         "accent": b["accent"]})
    return {
        "title": title, "kind": "cinematic", "width": W, "height": H, "fps": 24,
        "style": {"grade": "cinema", "subtitles": True, "captions": subtitle_style, "bloom": False, "vignette": True,
                  "grain": 0.018, "letterbox": 2.39 if letterbox and W > H else None,
                  "caption_overrides": {"highlight": b["accent"], "size": 0.05, "y": 0.84 if W > H else 0.72,
                                        "box_alpha": 0.45}},
        "voice": {"model": voice_model}, "cast": VOICES,
        "music": {"procedural": "emotional", "sections": sections, "bpm": 72},
        "timeline": timeline, "sfx_events": sfx, "ambience": ambience,
        "brand": b, "overlays": overlays, "shots": shots, "brief": br["meta"],
    }


def main():
    import argparse
    import json
    from pathlib import Path
    ap = argparse.ArgumentParser(description="production brief -> cinematic storyboard")
    ap.add_argument("brief")
    ap.add_argument("-o", "--out", default="storyboard.json")
    ap.add_argument("--format", default="16:9")
    ap.add_argument("--no-letterbox", action="store_true")
    a = ap.parse_args()
    sb = build(Path(a.brief).read_text(encoding="utf-8"), None, a.format, letterbox=not a.no_letterbox)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(sb, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(sb['shots'])} shots, {len(sb['timeline'])} lines -> {a.out}")


if __name__ == "__main__":
    main()
