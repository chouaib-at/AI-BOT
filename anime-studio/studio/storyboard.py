"""Turn an analysis of a reference video into an editable storyboard.

    python -m studio.storyboard analysis_out/analysis.json ref.mp4 -o my_project/

Writes my_project/storyboard.json plus one key frame per shot in my_project/frames/.
Re-rendering it gives a re-timed, re-graded animatic of the reference; swap the
frames for your own art (or AI-generated clips) and edit the lines to make a new video.
Also writes prompts.md: one AI image/video prompt per shot, ready for any generator.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

MOOD_TO_GRADE = {"red": "inferno", "gold": "gold", "blue": "night", "green": "dream", "dark": "night",
                 "neutral": "none", "mixed": "dusk"}


def from_analysis(analysis: dict, video: str | None, out_dir: str, use_frames: bool = True) -> dict:
    out = Path(out_dir)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    meta = analysis["meta"]
    max_motion = max([s["motion"] for s in analysis["shots"]] + [1])
    shots = []
    for s in analysis["shots"]:
        mid = (s["start"] + s["end"]) / 2
        energy = s["motion"] / max_motion
        shot = {
            "id": f"shot_{s['index'] + 1:02d}",
            "duration": round(s["duration"], 2),
            "intensity": round(min(1.0, 0.2 + energy), 2),
            "grade": "none" if use_frames and video else MOOD_TO_GRADE.get(s["mood"], "none"),
            "camera": {"move": s["camera"] if s["camera"] != "static" else "zoom_in",
                       "amount": round(0.06 + 0.12 * energy, 2)},
            "prompt": f"{s['mood']} toned anime shot ({s['camera']}), {s['duration']}s",
            "fx": [],
            "sfx": [],
            "transition": "cut",
        }
        if energy > 0.6:
            shot["shake"] = {"amount": round(0.004 + 0.012 * energy, 3), "decay": True}
            shot["sfx"].append({"type": "impact" if energy > 0.8 else "whoosh", "at": 0.0})
        if s["flash"]:
            shot["transition"] = "flash"
        if s["mood"] == "red" and energy > 0.4:
            shot["fx"].append({"type": "lightning", "rate": 1.5})
        if s["mood"] == "gold":
            shot["fx"].append("glow")
        if s.get("dialogue"):
            shot["line"] = {"who": "narrator", "text": s["dialogue"], "at": 0.2}
        if use_frames and video:
            rel = f"frames/{shot['id']}.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{mid:.3f}", "-i", video, "-frames:v", "1",
                            "-q:v", "2", str(out / rel)], check=True)
            shot["image"] = rel
        shots.append(shot)
    sb = {
        "title": f"Remix of {analysis['source']}",
        "width": 1280 if meta["width"] >= meta["height"] else 720,
        "height": 720 if meta["width"] >= meta["height"] else 1280,
        "fps": round(meta["fps"] or 24),
        "style": {"grade": "none", "subtitles": True, "bloom": True, "vignette": True, "grain": 0.02},
        "cast": {}, "music": {"procedural": "epic", "bpm": 96},
        "shots": shots,
    }
    (out / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False, indent=2))
    (out / "prompts.md").write_text(prompts_markdown(sb), encoding="utf-8")
    return sb


def prompts_markdown(sb: dict) -> str:
    prefix = (sb.get("style") or {}).get("prompt_prefix", "2D anime film still, cel shading, cinematic lighting")
    lines = [f"# Shot prompts — {sb.get('title', '')}", "",
             "Paste each into your image/video model (Higgsfield, Kling, Seedance, Midjourney, …).",
             "Save the result as the shot's `image` (still) or `video` (clip) in storyboard.json.", ""]
    cast = sb.get("cast") or {}
    for i, s in enumerate(sb["shots"], 1):
        who = (s.get("line") or {}).get("who")
        look = cast.get(who, {}).get("look", "") if who else ""
        cam = s.get("camera", {})
        cam = cam.get("move", "static") if isinstance(cam, dict) else cam
        lines += [f"## {i}. {s.get('id', '')}  ·  {s.get('duration')}s  ·  camera: {cam}",
                  f"**Image:** {prefix}, {s.get('prompt', '')}{', ' + look if look else ''}",
                  f"**Motion:** {cam.replace('_', ' ')} camera, anime action timing, {s.get('duration')} seconds"]
        if s.get("line"):
            lines.append(f"**Line ({who}):** {s['line'].get('text')}")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("analysis")
    ap.add_argument("video", nargs="?")
    ap.add_argument("-o", "--out", default="project")
    ap.add_argument("--no-frames", action="store_true", help="placeholder art instead of reference frames")
    a = ap.parse_args()
    sb = from_analysis(json.loads(Path(a.analysis).read_text()), a.video, a.out, not a.no_frames)
    print(f"{len(sb['shots'])} shots -> {Path(a.out) / 'storyboard.json'}")


if __name__ == "__main__":
    main()
