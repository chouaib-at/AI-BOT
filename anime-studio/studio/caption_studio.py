"""Caption Studio: put modern animated captions + overlays on any video.

    python -m studio.caption_studio video.mp4 -o out.mp4 \\
        --script script.txt            # optional: your own (translated) lines, mapped onto the speech
        --style pop                    # pop | karaoke | impact | classic | neon | boxed
        --location "عنابة|ANNABA · ALGERIA" --format 9:16 --cta "Bistro POS|قوة جديدة لأعمالك|اطلب الآن"

Writes the video plus .srt / .vtt next to it.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from . import captions as cp
from . import script as sc
from .media import decode_audio_mono, ffprobe

HL_BY_ROLE = {"villain": "#ff4d5e", "hero": "#ffc633"}


def transcribe_video(video: str, model: str = "small", language: str | None = None) -> dict:
    from faster_whisper import WhisperModel

    audio = decode_audio_mono(video, 16000)
    wm = WhisperModel(model, device="cpu", compute_type="int8")
    segs, info = wm.transcribe(audio, vad_filter=True, word_timestamps=True, language=language)
    cues = []
    for s in segs:
        words = [{"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word} for w in (s.words or [])]
        cues.append({"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip(),
                     "words": [{"start": w["start"], "end": w["end"]} for w in words], "_words": words})
    return {"language": info.language, "cues": cues}


def assign_roles(lines: list[dict]) -> list[dict]:
    """Give unattributed script lines a speaker from their scene's story beat."""
    from .director import BEAT_SPEAKER, classify

    titles = sorted({(l.get("scene", 0), l.get("scene_title", "")) for l in lines})
    n = len(titles)
    out = []
    for l in lines:
        l = dict(l)
        if not l.get("speaker"):
            idx = titles.index((l.get("scene", 0), l.get("scene_title", "")))
            l["role"] = BEAT_SPEAKER.get(classify(l.get("scene_title", ""), idx, n, [l["text"]]), "narrator")
        out.append(l)
    return out


def auto_highlight(cues: list[dict]) -> list[dict]:
    """Colour by speaker role and, when nothing is marked, highlight the last 1–2 words."""
    out = []
    for c in cues:
        c = dict(c)
        if c.get("speaker") in HL_BY_ROLE and not c.get("highlight"):
            c["highlight"] = HL_BY_ROLE[c["speaker"]]
        t = c["text"]
        if "[" not in t and "*" not in t and "\\N" not in t and "\n" not in t:
            words = t.split()
            if len(words) >= 3:
                k = 2 if len(words) >= 5 else 1
                c["text"] = " ".join(words[:-k]) + " [" + " ".join(words[-k:]) + "]"
        parts = sc.split_clauses(c["text"])
        if len(parts) == 2 and len(sc.strip_marks(c["text"])) > 24:
            c["text"] = parts[0] + "\\N" + parts[1]
        out.append(c)
    return out


def default_overlays(duration: float, location: str | None = None, cta: str | None = None,
                     logo: str | None = None, accent: str = "#ffc633") -> list[dict]:
    ov = []
    if location:
        title, _, sub = location.partition("|")
        ov.append({"type": "location", "title": title.strip(), "subtitle": sub.strip(), "start": 0.3,
                   "end": min(3.4, duration), "accent": accent})
        ov.append({"type": "location", "title": title.strip(), "subtitle": sub.strip(),
                   "start": max(0, duration - 3.3), "end": duration - 0.1, "accent": accent})
    if cta:
        parts = [p.strip() for p in cta.split("|")] + ["", "", ""]
        ov.append({"type": "cta", "title": parts[0], "subtitle": parts[1], "button": parts[2],
                   "start": max(0, duration - 3.0), "end": duration, "accent": accent, "y": 0.5})
    if logo:
        ov.append({"type": "logo", "image": logo, "position": "top_right", "size": 0.13, "start": 0, "end": duration})
    return ov


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("-o", "--out", default="captioned.mp4")
    ap.add_argument("--script", help="text file with your lines (scene format or one line per caption)")
    ap.add_argument("--cues", help="JSON list of cues (skips transcription)")
    ap.add_argument("--style", default="pop", choices=list(cp.STYLES))
    ap.add_argument("--format", default="source")
    ap.add_argument("--reframe", default="fit_blur", choices=["fit_blur", "crop"])
    ap.add_argument("--location")
    ap.add_argument("--cta")
    ap.add_argument("--logo")
    ap.add_argument("--accent", default="#ffc633")
    ap.add_argument("--whisper-model", default="small")
    ap.add_argument("--no-auto-highlight", action="store_true")
    ap.add_argument("--dub", action="store_true", help="replace the spoken lines with AI voices of your script")
    ap.add_argument("--voice-model", default="eleven_multilingual_v2")
    a = ap.parse_args()

    from .pipeline import process_video

    meta = ffprobe(a.video)
    if a.cues:
        cues = json.loads(Path(a.cues).read_text(encoding="utf-8"))
    else:
        print("· transcribing")
        tr = transcribe_video(a.video, a.whisper_model)
        cues = tr["cues"]
        print(f"  {len(cues)} speech segments ({tr['language']})")
        if a.script:
            lines = sc.script_lines(Path(a.script).read_text(encoding="utf-8"))
            if not lines:  # plain text: one caption per non-empty line
                lines = [{"text": ln.strip(), "role": None} for ln in Path(a.script).read_text(encoding="utf-8").splitlines() if ln.strip()]
            cues = sc.map_lines_to_cues(assign_roles(lines), cues)
            print(f"  mapped {len(lines)} script lines")
    if not a.no_auto_highlight:
        cues = auto_highlight(cues)
    overlays = default_overlays(meta["duration"], a.location, a.cta, a.logo, a.accent)
    audio_path = None
    if a.dub:
        from .dub import dub
        print("· dubbing")
        audio_path = str(Path(a.out).with_suffix(".dub.wav"))
        cues = dub(a.video, cues, audio_path, model=a.voice_model)
    print("· rendering")
    process_video(a.video, a.out, cues, a.style, {"highlight": a.accent}, overlays, a.format, a.reframe,
                  base=Path("."), audio_path=audio_path)
    stem = Path(a.out).with_suffix("")
    Path(f"{stem}.srt").write_text(cp.to_srt(cues), encoding="utf-8")
    Path(f"{stem}.vtt").write_text(cp.to_vtt(cues), encoding="utf-8")
    Path(f"{stem}.cues.json").write_text(json.dumps([{k: v for k, v in c.items() if not k.startswith("_")} for c in cues],
                                                    ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
