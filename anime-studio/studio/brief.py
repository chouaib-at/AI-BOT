"""Parse professional production briefs.

Understands the format agencies write:

    TITLE: BISTRO POS – THE LAST PIECE
    DURATION: 55 SECONDS
    FORMAT: Japanese live-action cinematic short film ...
    LANGUAGE: All dialogue and voice-over in Japanese. Arabic subtitles only.
    SCENE 1 – THE HOOK (00:00–00:07)
    VISUAL: Night. Heavy rain falls over ...
    CUSTOMER IN JAPANESE: 「このドレスが必要なんです。」
    ARABIC SUBTITLE: «أحتاج هذا الفستان...»
    JAPANESE VOICE-OVER: 「...」
    ON-SCREEN ARABIC TEXT: «كل تفصيلة مهمة.»

Returns a dict with meta + scenes, each scene with time range, visual description,
spoken lines (speaker, language, text, subtitle) and on-screen texts.
"""
from __future__ import annotations

import re

SCENE_RE = re.compile(
    r"^\s*(?:SCENE|Scene|SCÈNE|Scène|المشهد|مشهد)\s*([0-9٠-٩]+)\s*[-–—:]*\s*(.*?)\s*"
    r"(?:\(\s*(\d{1,2}):(\d{2})(?:[.,](\d+))?\s*[-–—]\s*(\d{1,2}):(\d{2})(?:[.,](\d+))?\s*\))?\s*$")
META_RE = re.compile(r"^\s*(TITLE|DURATION|FORMAT|LANGUAGE|CONTINUITY|STYLE|BRAND|LOCATION)\s*:\s*(.+)$", re.I)
FIELD_RE = re.compile(r"^\s*([A-Z][A-Z \-/']{1,60}?|[^:：]{1,40}?)\s*[:：]\s*(.*)$")
QUOTE_RE = re.compile(r"「(.+?)」|«(.+?)»|“(.+?)”|\"(.+?)\"")

LANGS = {"JAPANESE": "ja", "ARABIC": "ar", "FRENCH": "fr", "ENGLISH": "en", "DARIJA": "ar", "SPANISH": "es",
         "KOREAN": "ko", "CHINESE": "zh", "GERMAN": "de", "ITALIAN": "it", "TURKISH": "tr"}


def _quoted(s: str) -> str:
    m = QUOTE_RE.findall(s)
    if m:
        return " ".join(next(g for g in grp if g) for grp in m).strip()
    return s.strip().strip("«»「」\"“”")


def _ts(m, a, b):
    if m is None:
        return None
    return int(a) * 60 + int(b)


def is_brief(text: str) -> bool:
    t = text.upper()
    return ("VISUAL:" in t or "VISUEL:" in t) or bool(re.search(r"SCENE\s*\d+.*\(\s*\d{1,2}:\d{2}", t)) or \
        ("SUBTITLE" in t and "SCENE" in t)


def parse_brief(text: str) -> dict:
    meta: dict = {}
    scenes: list[dict] = []
    last_line = None
    field = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.upper() == "END." or line.upper() == "END":
            continue
        m = SCENE_RE.match(line)
        if m:
            start = int(m.group(3)) * 60 + int(m.group(4)) if m.group(3) else None
            end = int(m.group(6)) * 60 + int(m.group(7)) if m.group(6) else None
            scenes.append({"index": int(m.group(1).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))),
                           "title": m.group(2).strip(" –-"), "start": start, "end": end,
                           "visual": "", "lines": [], "onscreen": []})
            last_line, field = None, None
            continue
        if not scenes:
            mm = META_RE.match(line)
            if mm:
                meta[mm.group(1).lower()] = mm.group(2).strip()
            continue
        sc = scenes[-1]
        fm = FIELD_RE.match(line.lstrip("*-• "))
        key = fm.group(1).strip().upper() if fm else ""
        val = fm.group(2).strip() if fm else line
        if fm and key.startswith(("VISUAL", "VISUEL")):
            sc["visual"] = (sc["visual"] + " " + val).strip()
            field = "visual"
        elif fm and "SUBTITLE" in key or (fm and "ترجمة" in key):
            sub = _quoted(val)
            if last_line is not None and not last_line.get("subtitle"):
                last_line["subtitle"] = sub
            else:
                sc["lines"].append({"speaker": None, "role": "narrator", "lang": None, "text": "", "subtitle": sub,
                                    "kind": "subtitle_only"})
            field = None
        elif fm and ("ON-SCREEN" in key or "ONSCREEN" in key or "TEXT ON SCREEN" in key or "SUPER" == key):
            lang = next((v for k, v in LANGS.items() if k in key), None)
            sc["onscreen"].append({"text": _quoted(val), "lang": lang})
            field = None
        elif fm and ("VOICE-OVER" in key or "VOICEOVER" in key or "VOICE OVER" in key or key in ("VO", "V.O.", "NARRATOR")):
            lang = next((v for k, v in LANGS.items() if k in key), meta_lang(meta))
            last_line = {"speaker": "voice-over", "role": "narrator", "lang": lang, "text": _quoted(val),
                         "subtitle": None, "kind": "voiceover"}
            sc["lines"].append(last_line)
            field = None
        elif fm and (" IN " in f" {key} " or QUOTE_RE.search(val)) and key not in ("TITLE", "DURATION"):
            spk = re.split(r"\s+IN\s+", key)[0].strip().title()
            lang = next((v for k, v in LANGS.items() if k in key.split(" IN ")[-1]), meta_lang(meta))
            last_line = {"speaker": spk, "role": role_for_speaker(spk), "lang": lang, "text": _quoted(val),
                         "subtitle": None, "kind": "dialogue"}
            sc["lines"].append(last_line)
            field = None
        elif field == "visual":
            sc["visual"] = (sc["visual"] + " " + line).strip()
    duration = None
    if meta.get("duration"):
        d = re.search(r"(\d+)", meta["duration"])
        duration = int(d.group(1)) if d else None
    # fill missing scene times evenly
    total = duration or (scenes[-1]["end"] if scenes and scenes[-1]["end"] else 6 * max(1, len(scenes)))
    for i, s in enumerate(scenes):
        if s["start"] is None:
            s["start"] = scenes[i - 1]["end"] if i else 0
        if s["end"] is None:
            s["end"] = scenes[i + 1]["start"] if i + 1 < len(scenes) and scenes[i + 1]["start"] else \
                s["start"] + max(3, (total - s["start"]) / max(1, len(scenes) - i))
    return {"meta": meta, "duration": duration or (scenes[-1]["end"] if scenes else 0), "scenes": scenes}


def meta_lang(meta: dict) -> str | None:
    lang = meta.get("language", "").upper()
    for k, v in LANGS.items():
        if k in lang.split("SUBTITLE")[0]:
            return v
    return None


ROLE_WORDS = {
    "female": ["CUSTOMER", "WOMAN", "GIRL", "MOTHER", "CLIENTE", "SHE", "HEROINE", "WIFE", "زبونة", "الزبونة"],
    "civilian": ["OWNER", "SHOPKEEPER", "MANAGER", "MAN", "PATRON", "SELLER", "CHEF", "صاحب"],
    "hero": ["HERO", "البطل"],
    "villain": ["VILLAIN", "MONSTER", "الوحش"],
}


def role_for_speaker(name: str) -> str:
    n = name.upper()
    for role, words in ROLE_WORDS.items():
        if any(w in n for w in words):
            return role
    return re.sub(r"\W+", "_", name.lower()).strip("_") or "narrator"
