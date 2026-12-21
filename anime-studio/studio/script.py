"""Parse human-written scene scripts (Arabic / French / English / Darija).

Accepts the format people actually write, for example:

    المشهد 1 – غزو الأوراق
    «سأسيطر على مدينة عنابة بفوضى الأوراق!»
    المشهد 6 – الشكل النهائي للوحش
    * الوحش: «لن أسمح بانتهاء عصر الورق!»
    * البطل: «لقد انتهى زمن الفوضى الورقية!»

    Scene 2 - The restaurant nightmare
    Owner: "Too many orders!"

Returns scenes with titles and spoken lines (speaker optional).
"""
from __future__ import annotations

import re

SCENE_RE = re.compile(r"^\s*(?:#+\s*)?(?:المشهد|مشهد|Scene|SCENE|Scène|scène|Sc\.?|شوط)\s*([0-9٠-٩]+)?\s*[-–—:.)]*\s*(.*)$")
QUOTE_RE = re.compile(r"«([^»]+)»|“([^”]+)”|\"([^\"]+)\"|„([^“]+)“|「([^」]+)」")
SPEAKER_RE = re.compile(r"^\s*[*\-•·]?\s*([^:：«\"“]{1,30})\s*[:：]\s*(.*)$")

SPEAKER_ROLES = {
    "villain": ["الوحش", "الشرير", "الوحش الورقي", "villain", "monster", "méchant", "monstre", "le monstre", "lwahch", "الغول"],
    "hero": ["البطل", "hero", "héros", "le héros", "البطلة"],
    "narrator": ["الراوي", "المعلق", "narrator", "narrateur", "voix off", "voice over", "vo", "صوت"],
    "civilian": ["صاحب المطعم", "المدير", "الزبون", "owner", "manager", "client", "patron", "le patron", "الطباخ", "النادل"],
    "female": ["البطلة", "heroine", "héroïne", "المرأة", "woman", "femme"],
}

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def role_for(name: str | None) -> str:
    if not name:
        return "narrator"
    n = name.strip().lower()
    for role, names in SPEAKER_ROLES.items():
        if any(n == x.lower() or x.lower() in n for x in names):
            return role
    return re.sub(r"\s+", "_", n)[:24] or "narrator"


def parse_script(text: str) -> list[dict]:
    scenes: list[dict] = []

    def cur():
        if not scenes:
            scenes.append({"index": 1, "title": "", "lines": []})
        return scenes[-1]

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = SCENE_RE.match(line)
        if m and not QUOTE_RE.search(line):
            num = (m.group(1) or "").translate(ARABIC_DIGITS)
            scenes.append({"index": int(num) if num else len(scenes) + 1, "title": m.group(2).strip(), "lines": []})
            continue
        speaker = None
        body = line
        sm = SPEAKER_RE.match(line)
        if sm and (QUOTE_RE.search(sm.group(2)) or sm.group(2)):
            speaker, body = sm.group(1).strip(" *-•"), sm.group(2)
        quotes = [next(g for g in q.groups() if g) for q in QUOTE_RE.finditer(body)]
        if quotes:
            for q in quotes:
                cur()["lines"].append({"speaker": speaker, "role": role_for(speaker), "text": q.strip()})
        elif speaker:
            cur()["lines"].append({"speaker": speaker, "role": role_for(speaker), "text": body.strip(" *")})
        elif scenes and not scenes[-1]["lines"] and not scenes[-1]["title"]:
            scenes[-1]["title"] = line
        elif not QUOTE_RE.search(line) and len(line) < 140 and not scenes:
            scenes.append({"index": 1, "title": line, "lines": []})
        else:
            cur()["lines"].append({"speaker": None, "role": "narrator", "text": line.strip(" *")})
    return [s for s in scenes if s["lines"] or s["title"]]


def script_lines(text: str) -> list[dict]:
    """Flat list of spoken lines with their scene title."""
    out = []
    for sc in parse_script(text):
        for ln in sc["lines"]:
            out.append({**ln, "scene": sc["index"], "scene_title": sc["title"]})
    return out


def clauses(t: str) -> int:
    parts = re.split(r"\.\.\.|…|[.!?؟。！？]", t)
    return max(1, sum(1 for x in parts if sum(c.isalnum() for c in x) >= 2))


def split_clauses(t: str) -> list[str]:
    """Split text after sentence enders, keeping the punctuation with its clause."""
    parts = re.split(r"(?<=\.\.\.)\s+|(?<=…)\s+|(?<=[.!?؟。！？])\s+", t.strip())
    return [p for p in parts if p.strip()]


def strip_marks(t: str) -> str:
    return re.sub(r"[\[\]*]", "", t)


def _len(t: str) -> int:
    return max(1, sum(1 for c in t if c.isalnum()))


def map_lines_to_cues(lines: list[dict], cues: list[dict]) -> list[dict]:
    """Align script lines to transcript cues (speech segments).

    Each line takes a contiguous run of one or more cues; the alignment
    minimises the mismatch between each line's share of the text and its share
    of the speaking time (dynamic programming). If there are more lines than
    cues, the longest cues are split first.
    """
    cues = [dict(c) for c in cues if c.get("end", 0) > c.get("start", 0)]
    if not lines:
        return cues
    if not cues:
        return []
    while len(cues) < len(lines):
        i = max(range(len(cues)), key=lambda k: cues[k]["end"] - cues[k]["start"])
        c = cues[i]
        mid = (c["start"] + c["end"]) / 2
        cues[i:i + 1] = [{**c, "end": mid, "words": None}, {**c, "start": mid, "words": None}]
    n, m = len(lines), len(cues)
    L = [_len(x["text"]) for x in lines]
    C = [clauses(x["text"]) for x in lines]
    D = [c["end"] - c["start"] for c in cues]
    tl, td = sum(L), sum(D)
    INF = float("inf")
    best = [[INF] * (m + 1) for _ in range(n + 1)]
    back = [[0] * (m + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for i in range(1, n + 1):
        for j in range(i, m - (n - i) + 1):
            for k in range(i - 1, j):  # line i takes cues k..j-1
                if best[i - 1][k] == INF:
                    continue
                dur = cues[j - 1]["end"] - cues[k]["start"]
                gaps = sum(max(0.0, cues[q + 1]["start"] - cues[q]["end"]) for q in range(k, j - 1))
                ncue = j - k
                cost = ((L[i - 1] / tl - sum(D[k:j]) / td) ** 2 + 0.002 * (ncue - 1) + 0.01 * gaps / max(1.0, dur)
                        + 0.003 * max(0, C[i - 1] - ncue) + 0.004 * max(0, ncue - C[i - 1]))
                if best[i - 1][k] + cost < best[i][j]:
                    best[i][j], back[i][j] = best[i - 1][k] + cost, k
    out = []
    j = m
    spans = []
    for i in range(n, 0, -1):
        k = back[i][j]
        spans.append((k, j))
        j = k
    spans.reverse()
    for (k, j), ln in zip(spans, lines):
        parts = split_clauses(ln["text"])
        if j - k > 1 and len(parts) == j - k:
            for q, part in zip(range(k, j), parts):
                out.append({"start": cues[q]["start"], "end": cues[q]["end"], "text": part,
                            "speaker": ln.get("role"), "original": cues[q].get("text", "")})
            continue
        out.append({"start": cues[k]["start"], "end": cues[j - 1]["end"], "text": ln["text"],
                    "speaker": ln.get("role"), "original": " / ".join(c.get("text", "") for c in cues[k:j])})
    return out
