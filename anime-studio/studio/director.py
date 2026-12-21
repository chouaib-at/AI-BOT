"""Director: scene script + brand kit -> complete storyboard.

    python -m studio.director script.txt --brand brand.json -o project/storyboard.json

Each scene title is classified into a story beat (threat, problem, hero, fight,
product, climax, victory, ...). A beat decides the shots' camera moves, FX,
colour grade, sound design, music intensity and the AI-art prompt, and the
brand kit adds the location tag, logo and the call-to-action end card.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from . import script as sc

# --------------------------------------------------------------------------- locations

LOCATIONS = {
    "annaba": {"ar": "عنابة", "label": "ANNABA · ALGERIA",
               "scene": "Annaba, Algeria: the Cours de la Révolution boulevard with palm trees and French colonial "
                        "white buildings, the Basilica of Saint Augustine on the green hill, Mediterranean sea"},
    "alger": {"ar": "الجزائر العاصمة", "label": "ALGER · ALGERIA",
              "scene": "Algiers, Algeria: white Haussmann buildings of the Casbah bay, Notre-Dame d'Afrique on the cliff, "
                       "Mediterranean harbour"},
    "oran": {"ar": "وهران", "label": "ORAN · ALGERIA",
             "scene": "Oran, Algeria: Santa Cruz fort on Murdjadjo mountain, Front de Mer boulevard, Mediterranean port"},
    "constantine": {"ar": "قسنطينة", "label": "CONSTANTINE · ALGERIA",
                    "scene": "Constantine, Algeria: suspension bridges over the Rhumel gorge, old city on the rock"},
    "setif": {"ar": "سطيف", "label": "SÉTIF · ALGERIA",
              "scene": "Sétif, Algeria: Ain El Fouara fountain, wide boulevards"},
    "tlemcen": {"ar": "تلمسان", "label": "TLEMCEN · ALGERIA",
                "scene": "Tlemcen, Algeria: Mansourah minaret, Andalusian architecture, green hills"},
}

STYLE_PREFIX = {
    "anime": "2D anime film still, cel shading, dramatic cinematic lighting, highly detailed background art, 16:9",
    "anime_vertical": "2D anime film still, cel shading, dramatic cinematic lighting, highly detailed background art, "
                      "vertical 9:16 composition",
    "ghibli": "hand-painted anime film still, soft watercolour backgrounds, warm light, gentle cel shading",
    "cyber": "anime cyberpunk still, neon rim light, rain reflections, high contrast, cel shading",
}

# --------------------------------------------------------------------------- beats

BEATS = {
    "threat": {
        "kw": ["غزو", "هجوم", "اجتياح", "invasion", "attack", "attaque", "threat", "menace", "arrive", "تهديد", "ظهور"],
        "grade": "inferno", "intensity": 0.45,
        "insert": {"camera": {"move": "crane_up", "amount": 0.2}, "fx": ["lightning", "embers"], "sfx": [{"type": "thunder"}],
                   "prompt": "the {villain} rises above {place}, storm clouds, lightning, citizens look up in fear",
                   "duration": 2.2, "transition": "fade"},
        "line": {"camera": {"move": "push", "amount": 0.18, "ease": "snap"}, "fx": ["lightning", "glow"],
                 "shake": {"amount": 0.006}, "sfx": [{"type": "boom"}],
                 "prompt": "extreme close-up of the {villain}, glowing eyes, menacing, {place} in the background"},
    },
    "problem": {
        "kw": ["كابوس", "مشكل", "فوضى", "ضغط", "nightmare", "chaos", "problem", "probl", "cauchemar", "rush", "stress", "مطعم"],
        "grade": "dusk", "intensity": 0.5,
        "insert": {"camera": {"move": "dutch", "amount": 0.12}, "fx": ["speedlines"], "shake": {"amount": 0.008, "decay": False},
                   "sfx": [{"type": "whoosh"}, {"type": "glass", "at": 0.8}],
                   "prompt": "busy {business} interior in {place}, paper order tickets and receipts flying everywhere, "
                             "overwhelmed staff, customers waiting", "duration": 1.8},
        "line": {"camera": {"move": "zoom_in", "amount": 0.14}, "fx": [],
                 "prompt": "stressed {business} owner holding a long paper receipt, shouting, papers flying, close-up"},
    },
    "hero": {
        "kw": ["ولادة", "البطل", "ظهور البطل", "hero", "héros", "birth", "naissance", "awaken", "réveil", "نهوض"],
        "grade": "gold", "intensity": 0.6,
        "insert": {"camera": {"move": "tilt_down", "amount": 0.15}, "fx": ["glow", "aura"],
                   "sfx": [{"type": "riser", "dur": 2.0}, {"type": "shimmer"}],
                   "prompt": "a pillar of golden light descends on {landmark}, clouds parting", "duration": 2.0,
                   "transition": "flash"},
        "line": {"camera": {"move": "zoom_in", "amount": 0.15}, "fx": ["aura", "glow"], "sfx": [{"type": "power_up"}],
                 "prompt": "the {hero} materialises in a blinding golden light, heroic low angle"},
    },
    "fight": {
        "kw": ["مواجهة", "معركة", "قتال", "صراع", "fight", "battle", "combat", "clash", "affrontement", "duel", "confront"],
        "grade": "inferno", "intensity": 0.85,
        "insert": {"camera": {"move": "push", "amount": 0.2, "ease": "snap"}, "fx": [{"type": "speedlines", "strength": 0.55},
                   {"type": "impact", "at": 0.35, "frames": 2}, "glow"], "shake": {"amount": 0.02, "decay": False},
                   "sfx": [{"type": "beam"}, {"type": "impact", "at": 0.35}],
                   "prompt": "the {villain} fires a red energy beam, the {hero} blocks it with a glowing golden shield",
                   "duration": 1.6, "transition": "flash"},
        "line": {"camera": {"move": "zoom_in", "amount": 0.12}, "fx": ["embers", "lightning"],
                 "prompt": "the {villain} and the {hero} face each other on the boulevard of {place}"},
    },
    "product": {
        "kw": ["قوة", "نظام", "الحل", "منتج", "power", "system", "solution", "produit", "système", "pos", "app", "تطبيق"],
        "grade": "gold", "intensity": 0.6,
        "insert": {"camera": {"move": "zoom_in", "amount": 0.12}, "fx": ["glow", "aura"], "sfx": [{"type": "shimmer"}],
                   "prompt": "the {hero} summons glowing golden holographic screens showing {product_ui}",
                   "duration": 2.0, "brand_title": True},
        "line": {"camera": {"move": "pan_left", "amount": 0.1}, "fx": ["glow"],
                 "prompt": "smiling {business} staff using a tablet with {product_ui}, clean modern interior, "
                           "golden holographic interface panels around"},
    },
    "climax": {
        "kw": ["النهائي", "الأخير", "غضب", "final", "ultime", "rage", "transformation", "climax", "الشكل"],
        "grade": "inferno", "intensity": 0.95,
        "insert": {"camera": {"move": "zoom_out", "amount": 0.2}, "fx": [{"type": "lightning", "rate": 3.5}, "glow", "embers"],
                   "shake": {"amount": 0.008, "decay": False}, "sfx": [{"type": "thunder"}, {"type": "boom", "at": 0.3}],
                   "prompt": "the {villain} transforms into a colossal final form, a tornado of paper, low angle",
                   "duration": 1.8},
        "line": {"camera": {"move": "push", "amount": 0.18, "ease": "snap"}, "fx": [{"type": "lightning", "rate": 3}, "glow"],
                 "shake": {"amount": 0.006},
                 "prompt": "close-up of the {villain}'s furious face, red eyes, lightning"},
    },
    "revolution": {
        "kw": ["الثورة", "الرقمي", "المستقبل", "digital", "numérique", "future", "avenir", "revolution", "révolution"],
        "grade": "gold", "intensity": 0.75,
        "insert": {"camera": {"move": "push", "amount": 0.15}, "fx": ["glow", {"type": "shockwave", "at": 0.1}],
                   "sfx": [{"type": "riser", "dur": 1.2}, {"type": "boom", "at": 1.2}],
                   "prompt": "a golden digital grid spreads across {place}, paper turns into light", "duration": 1.6},
        "line": {"camera": {"move": "zoom_in", "amount": 0.14}, "fx": ["aura", "glow"],
                 "prompt": "the {hero} charges golden energy in the chest emblem, heroic close-up"},
    },
    "finish": {
        "kw": ["القاضية", "الضربة", "النهاية", "انتصار", "finish", "final blow", "coup", "victoire", "victory", "end"],
        "grade": "gold", "intensity": 1.0,
        "insert": {"camera": {"move": "push", "amount": 0.25, "ease": "snap"},
                   "fx": [{"type": "speedlines", "strength": 0.6}, {"type": "impact", "at": 0.9, "frames": 3},
                          {"type": "flash", "at": 1.0, "life": 0.5}, "glow"], "shake": {"amount": 0.025},
                   "sfx": [{"type": "riser", "dur": 0.9}, {"type": "punch", "at": 0.9}, {"type": "boom", "at": 0.95}],
                   "prompt": "the {hero} delivers a final golden strike, the {villain} explodes into harmless paper",
                   "duration": 1.8, "transition": "flash"},
        "line": {"camera": {"move": "push", "amount": 0.2, "ease": "snap"}, "fx": [{"type": "speedlines", "strength": 0.5}, "glow"],
                 "shake": {"amount": 0.012},
                 "prompt": "the {hero} in a dynamic finishing pose, energy fist, extreme perspective"},
    },
    "calm": {
        "kw": ["هدوء", "سلام", "peace", "calme", "paix", "after", "بعد"],
        "grade": "dream", "intensity": 0.25,
        "insert": None,
        "line": {"camera": {"move": "zoom_out", "amount": 0.1}, "fx": ["glow"],
                 "prompt": "peaceful sunny {place}, people walking, clean streets, the {hero} watches from afar"},
    },
}

BEAT_SPEAKER = {"threat": "villain", "problem": "civilian", "hero": "hero", "fight": "villain", "product": "hero",
                "climax": "villain", "revolution": "hero", "finish": "hero", "calm": "narrator"}

ORDER_FALLBACK = ["threat", "problem", "hero", "fight", "product", "climax", "revolution", "finish"]

DEFAULT_CAST = {
    "villain": {"look": "giant monster made of crumpled paper receipts and order tickets, glowing red eyes",
                "voice_id": "N2lVS1w4EtoT3dr4eOWO", "style": 0.75, "stability": 0.3, "color": "#ff4d5e"},
    "hero": {"look": "sleek black and gold armored hero with a glowing golden emblem and a white cape",
             "voice_id": "IKne3meq5aSn9XLyUdCD", "style": 0.6, "stability": 0.35, "color": "#ffc633"},
    "civilian": {"look": "restaurant owner in his 40s with glasses and a beard, navy blazer",
                 "voice_id": "onwK4e9ZLuTAKqWW03F9", "style": 0.55, "stability": 0.4},
    "narrator": {"voice_id": "JBFqnCBsd6RMkjVDRZzb", "style": 0.35, "stability": 0.5},
    "female": {"voice_id": "EXAVITQu4vr4xnSDxMaL", "style": 0.5, "stability": 0.4},
}

DEFAULT_BRAND = {
    "name": "Bistro POS", "business": "restaurant", "location": "annaba",
    "product_ui": "a point-of-sale dashboard with orders, kitchen tickets, payments and a sales growth chart",
    "tagline": "قوة جديدة لأعمالك", "cta": "اطلب عرضك الآن", "accent": "#ffc633", "logo": None,
    "narrator_line": None,
}


def classify(title: str, idx: int, n: int, line_texts: list[str]) -> str:
    t = (title + " " + " ".join(line_texts)).lower()
    title_l = title.lower()
    scores = {}
    for beat, spec in BEATS.items():
        scores[beat] = sum(2 if k.lower() in title_l else (1 if k.lower() in t else 0) for k in spec["kw"])
    best = max(scores, key=scores.get)
    if scores[best] > 0:
        return best
    # position-based fallback through the classic arc
    return ORDER_FALLBACK[min(len(ORDER_FALLBACK) - 1, int(idx / max(1, n - 1) * (len(ORDER_FALLBACK) - 1)))]


def _fmt(prompt: str, ctx: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(ctx.get(m.group(1), m.group(0))), prompt)


def direct(script_text: str, brand: dict | None = None, fmt: str = "16:9", visual: str = "anime",
           caption_style: str = "pop", voice_model: str = "eleven_multilingual_v2", inserts: bool = True,
           end_card: bool = True) -> dict:
    b = {**DEFAULT_BRAND, **(brand or {})}
    loc = LOCATIONS.get(str(b.get("location", "")).lower(), None)
    place_scene = loc["scene"] if loc else (b.get("location_scene") or b.get("location") or "a modern city")
    place_short = (loc["label"].split(" · ")[0].title() if loc else (b.get("location") or "the city"))
    cast = {k: dict(v) for k, v in DEFAULT_CAST.items()}
    for k, v in (b.get("cast") or {}).items():
        cast.setdefault(k, {}).update(v)
    ctx = {"villain": cast["villain"]["look"], "hero": cast["hero"]["look"], "place": place_short,
           "landmark": place_scene, "business": b["business"], "product_ui": b["product_ui"], "brand": b["name"]}
    W, H = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (1080, 1080)}.get(fmt, (1280, 720))
    prefix = STYLE_PREFIX.get(visual + ("_vertical" if fmt == "9:16" and visual + "_vertical" in STYLE_PREFIX else ""),
                              STYLE_PREFIX.get(visual, STYLE_PREFIX["anime"]))
    scenes = sc.parse_script(script_text)
    shots: list[dict] = []
    n = len(scenes)
    for si, scene in enumerate(scenes):
        beat = classify(scene["title"], si, n, [l["text"] for l in scene["lines"]])
        spec = BEATS[beat]
        base = {"grade": spec["grade"], "intensity": spec["intensity"], "scene": scene["index"],
                "scene_title": scene["title"], "beat": beat}
        if inserts and spec.get("insert"):
            ins = dict(spec["insert"])
            shot = {**base, "id": f"s{scene['index']}_{beat}_insert", "duration": ins.pop("duration", 1.8),
                    "prompt": f"{prefix}, " + _fmt(ins.pop("prompt"), ctx) + f", {place_scene}"}
            if ins.pop("brand_title", False):
                shot["text"] = {"content": b["name"], "style": "title", "color": b["accent"], "at": 0.5}
            shot.update(ins)
            shots.append(shot)
        for li, ln in enumerate(scene["lines"] or [{"text": "", "role": "narrator"}]):
            ls = dict(spec["line"])
            role = ln.get("role") or "narrator"
            if not ln.get("speaker") and role == "narrator":
                role = BEAT_SPEAKER.get(beat, "narrator")
            if role not in cast:
                cast[role] = {"voice_id": DEFAULT_CAST["narrator"]["voice_id"]}
            prompt = _fmt(ls.pop("prompt"), ctx)
            if role in ("villain", "hero") and beat in ("product", "calm") and li > 0:
                prompt = f"close-up of the {cast[role].get('look', role)}"
            elif role == "villain" and "villain" not in ls.get("prompt", "") and beat not in ("threat", "climax", "fight"):
                prompt = f"the {cast['villain']['look']} roars, papers swirling, {place_short}"
            elif role == "hero" and beat in ("fight",):
                prompt = f"the {cast['hero']['look']} answers with determination, golden energy"
            shot = {**base, "id": f"s{scene['index']}_{beat}_{li + 1}", "duration": "auto",
                    "prompt": f"{prefix}, {prompt}, {place_scene}", "transition": "cut", **ls}
            if ln.get("text"):
                shot["line"] = {"who": role, "text": ln["text"], "at": 0.25}
            else:
                shot["duration"] = 2.0
            shots.append(shot)
    if end_card:
        tag = b.get("narrator_line") or f"{b['name']}، {b['tagline']}"
        shots.append({"id": "end_card", "duration": "auto", "grade": "dream", "intensity": 0.2, "beat": "calm",
                      "transition": "crossfade", "fade_out": True, "camera": {"move": "zoom_out", "amount": 0.1},
                      "prompt": f"{prefix}, wide establishing shot of peaceful sunny {place_scene}, golden hour",
                      "line": {"who": "narrator", "text": tag, "subtitle": " ", "at": 0.4},
                      "_end_card": True})
    overlays = []
    if loc:
        overlays.append({"type": "location", "title": loc["ar"], "subtitle": loc["label"], "start": 0.3, "end": 3.4,
                         "accent": b["accent"]})
    if b.get("logo"):
        overlays.append({"type": "logo", "image": b["logo"], "position": "top_right", "size": 0.12, "start": 0.0})
    sb = {
        "title": f"{b['name']} — anime ad", "width": W, "height": H, "fps": 24,
        "style": {"grade": "none", "subtitles": True, "captions": caption_style, "bloom": True, "vignette": True,
                  "grain": 0.0, "prompt_prefix": prefix,
                  "caption_overrides": {"highlight": b["accent"], **({"y": 0.74} if H > W else {})}},
        "voice": {"model": voice_model}, "cast": cast, "music": {"procedural": "epic", "bpm": 100},
        "brand": b, "overlays": overlays, "shots": shots,
    }
    return sb


def finalize_end_card(sb: dict, shots_timed: list[dict]) -> None:
    """Called by the renderer once timings are known: adds CTA/location overlays on the end card."""
    b = sb.get("brand") or {}
    for s in shots_timed:
        if s.get("_end_card"):
            a, e = s["_start"], s["_start"] + s["duration"]
            ov = sb.setdefault("_runtime_overlays", [])
            ov.append({"type": "cta", "title": b.get("name", ""), "subtitle": b.get("tagline", ""),
                       "button": b.get("cta", ""), "start": a + 0.5, "end": e, "accent": b.get("accent", "#ffc633"),
                       "y": 0.5})
            loc = LOCATIONS.get(str(b.get("location", "")).lower())
            if loc:
                ov.append({"type": "location", "title": loc["ar"], "subtitle": loc["label"], "start": a + 0.2,
                           "end": e - 0.1, "accent": b.get("accent", "#ffc633")})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("script")
    ap.add_argument("--brand", help="brand kit JSON")
    ap.add_argument("--format", default="16:9", choices=["16:9", "9:16", "1:1"])
    ap.add_argument("--visual", default="anime", choices=list(k for k in STYLE_PREFIX if not k.endswith("_vertical")))
    ap.add_argument("--captions", default="pop")
    ap.add_argument("--voice-model", default="eleven_multilingual_v2")
    ap.add_argument("-o", "--out", default="storyboard.json")
    a = ap.parse_args()
    brand = json.loads(Path(a.brand).read_text(encoding="utf-8")) if a.brand else None
    sb = direct(Path(a.script).read_text(encoding="utf-8"), brand, a.format, a.visual, a.captions, a.voice_model)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(sb['shots'])} shots -> {a.out}")
    for s in sb["shots"]:
        print(f"  {s['id']:<28} {s.get('beat', ''):<10} {(s.get('line') or {}).get('text', '')}")


if __name__ == "__main__":
    main()
