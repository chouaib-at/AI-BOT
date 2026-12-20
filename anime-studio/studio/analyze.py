"""Second-by-second video analyzer.

Breaks a reference video down into:
  * metadata (resolution, fps, duration, audio)
  * shots (scene cuts) with an estimated camera move per shot
  * one row per second: thumbnail, brightness, saturation, dominant colours,
    colour mood, motion energy, loudness, flash detection, spoken words
  * an HTML report you can open in a browser

Usage:
    python -m studio.analyze path/to/video.mp4 -o out_dir [--no-transcribe]
"""
from __future__ import annotations

import argparse
import html
import json
import math
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .media import ffprobe, decode_audio_mono

# --------------------------------------------------------------------------- helpers


def _hex(bgr) -> str:
    b, g, r = (int(x) for x in bgr)
    return f"#{r:02x}{g:02x}{b:02x}"


def dominant_colors(img_bgr: np.ndarray, k: int = 4) -> list[dict]:
    small = cv2.resize(img_bgr, (64, 36), interpolation=cv2.INTER_AREA)
    data = small.reshape(-1, 3).astype(np.float32)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
    _, labels, centers = cv2.kmeans(data, k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.flatten(), minlength=k)
    order = np.argsort(-counts)
    return [{"hex": _hex(centers[i]), "share": round(float(counts[i] / counts.sum()), 3)} for i in order]


def color_mood(img_bgr: np.ndarray) -> str:
    hsv = cv2.cvtColor(cv2.resize(img_bgr, (96, 54)), cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0].astype(int), hsv[..., 1], hsv[..., 2]
    vivid = (s > 90) & (v > 60)
    if vivid.mean() < 0.15:
        return "dark" if v.mean() < 70 else "neutral"
    hv = h[vivid]
    red = ((hv < 8) | (hv > 170)).mean()
    gold = ((hv >= 12) & (hv <= 35)).mean()
    blue = ((hv >= 90) & (hv <= 130)).mean()
    green = ((hv >= 40) & (hv <= 85)).mean()
    best = max([("red", red), ("gold", gold), ("blue", blue), ("green", green)], key=lambda x: x[1])
    return best[0] if best[1] > 0.35 else "mixed"


def camera_move(frame_a: np.ndarray, frame_b: np.ndarray) -> dict:
    """Estimate global camera motion between two frames with dense optical flow."""
    ga = cv2.cvtColor(cv2.resize(frame_a, (192, 108)), cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(cv2.resize(frame_b, (192, 108)), cv2.COLOR_BGR2GRAY)
    flow = cv2.calcOpticalFlowFarneback(ga, gb, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    dx, dy = float(np.median(flow[..., 0])), float(np.median(flow[..., 1]))
    hgt, wid = ga.shape
    yy, xx = np.mgrid[0:hgt, 0:wid].astype(np.float32)
    rx, ry = xx - wid / 2, yy - hgt / 2
    norm = np.sqrt(rx**2 + ry**2) + 1e-6
    radial = float(np.mean((flow[..., 0] * rx + flow[..., 1] * ry) / norm))
    mag = float(np.mean(np.linalg.norm(flow, axis=2)))
    if mag < 0.25:
        label = "static"
    elif abs(radial) > max(abs(dx), abs(dy)) * 0.8 and abs(radial) > 0.2:
        label = "zoom_in" if radial > 0 else "zoom_out"
    elif abs(dx) >= abs(dy):
        label = "pan_left" if dx > 0 else "pan_right"  # content moves right => camera pans left
    else:
        label = "tilt_up" if dy > 0 else "tilt_down"
    return {"move": label, "dx": round(dx, 2), "dy": round(dy, 2), "radial": round(radial, 2), "magnitude": round(mag, 2)}


def detect_cuts(path: str, threshold: float = 32.0) -> list[float]:
    try:
        from scenedetect import ContentDetector, detect
    except ImportError:  # pragma: no cover
        return []
    scenes = detect(path, ContentDetector(threshold=threshold, min_scene_len=12))
    return [round(s[0].get_seconds(), 3) for s in scenes[1:]]


def transcribe(audio16k: np.ndarray, model_size: str = "base") -> dict:
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return {"language": None, "segments": [], "error": "faster-whisper not installed"}
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segs, info = model.transcribe(audio16k, vad_filter=True, word_timestamps=True)
    out = []
    for s in segs:
        out.append({
            "start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
            "words": [{"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word} for w in (s.words or [])],
        })
    return {"language": info.language, "segments": out}


# --------------------------------------------------------------------------- main analysis


def analyze(video: str, out_dir: str, do_transcribe: bool = True, whisper_model: str = "base",
            progress=lambda msg: None) -> dict:
    out = Path(out_dir)
    (out / "thumbs").mkdir(parents=True, exist_ok=True)
    meta = ffprobe(video)
    dur, fps = meta["duration"], meta["fps"] or 24.0
    n_sec = int(math.ceil(dur))

    progress("decoding video frames")
    cap = cv2.VideoCapture(video)
    per_sec_frames: dict[int, list[np.ndarray]] = {}
    motion: dict[int, list[float]] = {}
    luma: list[tuple[float, float]] = []  # (t, mean brightness) for flash detection
    prev = None
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t = idx / fps
        sec = int(t)
        g = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        luma.append((t, float(g.mean())))
        if prev is not None:
            motion.setdefault(sec, []).append(float(np.mean(np.abs(g - prev))))
        prev = g
        # keep first, middle and last-ish frame of each second
        if idx % max(1, int(round(fps / 2))) == 0:
            per_sec_frames.setdefault(sec, []).append(frame)
        idx += 1
    cap.release()

    progress("detecting scene cuts")
    cuts = detect_cuts(video)

    progress("analysing audio")
    audio16 = decode_audio_mono(video, 16000) if meta.get("has_audio") else np.zeros(int(dur * 16000), np.float32)
    rms_db = []
    for s in range(n_sec):
        chunk = audio16[s * 16000:(s + 1) * 16000]
        rms = float(np.sqrt(np.mean(chunk**2))) if len(chunk) else 0.0
        rms_db.append(round(20 * math.log10(rms + 1e-9), 1))

    transcript = {"language": None, "segments": []}
    if do_transcribe and meta.get("has_audio"):
        progress("transcribing speech (whisper)")
        try:
            transcript = transcribe(audio16, whisper_model)
        except Exception as e:  # noqa: BLE001
            transcript = {"language": None, "segments": [], "error": str(e)}

    progress("building per-second rows")
    lum_arr = np.array([l for _, l in luma]) if luma else np.zeros(1)
    lum_med = float(np.median(lum_arr))
    seconds = []
    for s in range(n_sec):
        frames = per_sec_frames.get(s) or per_sec_frames.get(s - 1) or []
        if not frames:
            continue
        mid = frames[len(frames) // 2]
        thumb_rel = f"thumbs/s{s:04d}.jpg"
        cv2.imwrite(str(out / thumb_rel), cv2.resize(mid, (320, int(320 * mid.shape[0] / mid.shape[1]))),
                    [cv2.IMWRITE_JPEG_QUALITY, 82])
        hsv = cv2.cvtColor(mid, cv2.COLOR_BGR2HSV)
        sec_lum = [l for t, l in luma if s <= t < s + 1]
        flash = bool(sec_lum and max(sec_lum) > lum_med + 60)
        words = []
        for seg in transcript.get("segments", []):
            for w in seg.get("words") or []:
                if s <= w["start"] < s + 1:
                    words.append(w["word"])
        m = float(np.mean(motion.get(s, [0.0])))
        seconds.append({
            "t": s,
            "thumb": thumb_rel,
            "brightness": round(float(hsv[..., 2].mean()) / 255, 3),
            "saturation": round(float(hsv[..., 1].mean()) / 255, 3),
            "palette": dominant_colors(mid),
            "mood": color_mood(mid),
            "motion": round(m, 2),
            "energy": "high" if m > 18 else "medium" if m > 7 else "low",
            "flash": flash,
            "cut": any(s <= c < s + 1 for c in cuts),
            "loudness_db": rms_db[s] if s < len(rms_db) else None,
            "speech": "".join(words).strip(),
            "camera": camera_move(frames[0], frames[-1]) if len(frames) > 1 else {"move": "static"},
        })

    progress("summarising shots")
    bounds = [0.0] + cuts + [dur]
    shots = []
    for i in range(len(bounds) - 1):
        a, b = bounds[i], bounds[i + 1]
        if b - a < 0.05:
            continue
        rows = [r for r in seconds if a <= r["t"] + 0.5 < b] or [min(seconds, key=lambda r: abs(r["t"] - a))]
        moods = [r["mood"] for r in rows]
        lines = [seg["text"] for seg in transcript.get("segments", []) if a <= seg["start"] < b]
        shots.append({
            "index": len(shots), "start": round(a, 2), "end": round(b, 2), "duration": round(b - a, 2),
            "thumb": rows[len(rows) // 2]["thumb"],
            "mood": max(set(moods), key=moods.count),
            "motion": round(float(np.mean([r["motion"] for r in rows])), 2),
            "camera": rows[len(rows) // 2]["camera"]["move"],
            "flash": any(r["flash"] for r in rows),
            "dialogue": " ".join(lines),
        })

    result = {
        "source": Path(video).name, "meta": meta, "cuts": cuts, "shots": shots,
        "seconds": seconds, "transcript": transcript,
        "summary": {
            "n_shots": len(shots),
            "avg_shot_length": round(dur / max(1, len(shots)), 2),
            "cuts_per_minute": round(len(cuts) / dur * 60, 1) if dur else 0,
            "dominant_moods": _counts([r["mood"] for r in seconds]),
            "high_energy_seconds": sum(r["energy"] == "high" for r in seconds),
            "flash_seconds": [r["t"] for r in seconds if r["flash"]],
        },
    }
    (out / "analysis.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    (out / "report.html").write_text(render_report(result, out), encoding="utf-8")
    progress("done")
    return result


def _counts(items):
    c: dict[str, int] = {}
    for x in items:
        c[x] = c.get(x, 0) + 1
    return dict(sorted(c.items(), key=lambda kv: -kv[1]))


# --------------------------------------------------------------------------- HTML report


def render_report(a: dict, base: Path | None = None) -> str:
    """HTML report; with `base`, thumbnails are embedded so the file stands alone."""
    import base64

    def src(rel: str) -> str:
        if base is None or not (base / rel).exists():
            return rel
        return "data:image/jpeg;base64," + base64.b64encode((base / rel).read_bytes()).decode()

    e = html.escape
    m = a["meta"]
    rows = []
    for r in a["seconds"]:
        sw = "".join(f'<span class="sw" style="background:{p["hex"]};flex:{p["share"]}"></span>' for p in r["palette"])
        db = r["loudness_db"] if r["loudness_db"] is not None else -90
        tags = " ".join(t for t, on in [("CUT", r["cut"]), ("FLASH", r["flash"])] if on)
        rows.append(f"""<tr class="{'cut' if r['cut'] else ''}">
<td class="t">{r['t']:02d}s</td><td><img src="{src(r['thumb'])}" loading="lazy"></td>
<td><div class="pal">{sw}</div><small>{r['mood']}</small></td>
<td><div class="bar"><i style="width:{min(100, r['motion'] * 3):.0f}%"></i></div><small>{r['energy']} ({r['motion']})</small></td>
<td><div class="bar a"><i style="width:{max(0, min(100, (db + 60) * 1.8)):.0f}%"></i></div><small>{db} dB</small></td>
<td>{e(r['camera']['move'])}</td><td><b>{tags}</b></td><td class="sp">{e(r['speech'])}</td></tr>""")
    shots = "".join(
        f"<tr><td>#{s['index'] + 1}</td><td><img src='{src(s['thumb'])}'></td><td>{s['start']:.2f}–{s['end']:.2f}s<br><small>{s['duration']}s</small></td>"
        f"<td>{s['mood']}</td><td>{s['camera']}</td><td>{s['motion']}</td><td>{e(s['dialogue'])}</td></tr>" for s in a["shots"])
    segs = "".join(f"<li><code>{s['start']:.1f}–{s['end']:.1f}s</code> {e(s['text'])}</li>" for s in a["transcript"].get("segments", []))
    su = a["summary"]
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Analysis · {e(a['source'])}</title>
<style>
body{{font:14px/1.45 system-ui,sans-serif;background:#0e0f13;color:#e7e7ea;margin:0;padding:24px 32px}}
h1{{font-size:22px;margin:0 0 4px}}h2{{margin-top:32px;font-size:17px;border-bottom:1px solid #2a2c35;padding-bottom:6px}}
.kpis{{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}}.k{{background:#181a21;border:1px solid #262833;border-radius:10px;padding:10px 14px}}
.k b{{display:block;font-size:20px}}.k small{{color:#9a9cab}}
table{{border-collapse:collapse;width:100%}}td,th{{padding:6px 8px;border-bottom:1px solid #1f212a;vertical-align:middle;text-align:left}}
th{{color:#9a9cab;font-weight:500;font-size:12px;text-transform:uppercase;letter-spacing:.04em}}
img{{width:170px;border-radius:6px;display:block}}tr.cut td{{background:#1d1520}}.t{{font-weight:700;font-variant-numeric:tabular-nums}}
.pal{{display:flex;width:120px;height:18px;border-radius:4px;overflow:hidden}}.sw{{display:block}}
.bar{{width:110px;height:8px;background:#23252f;border-radius:4px;overflow:hidden}}.bar i{{display:block;height:100%;background:#f4b740}}.bar.a i{{background:#5aa9ff}}
small{{color:#9a9cab}}.sp{{max-width:260px}}code{{color:#f4b740}}
</style></head><body>
<h1>Second-by-second analysis</h1><small>{e(a['source'])}</small>
<div class="kpis">
<div class="k"><b>{m['duration']:.1f}s</b><small>duration</small></div>
<div class="k"><b>{m['width']}×{m['height']}</b><small>{m['fps']:.0f} fps · {e(m.get('vcodec') or '')}</small></div>
<div class="k"><b>{su['n_shots']}</b><small>shots · avg {su['avg_shot_length']}s</small></div>
<div class="k"><b>{su['cuts_per_minute']}</b><small>cuts / minute</small></div>
<div class="k"><b>{su['high_energy_seconds']}</b><small>high-energy seconds</small></div>
<div class="k"><b>{e(a['transcript'].get('language') or '–')}</b><small>spoken language</small></div>
</div>
<h2>Shots</h2><table><tr><th>#</th><th>frame</th><th>time</th><th>mood</th><th>camera</th><th>motion</th><th>dialogue</th></tr>{shots}</table>
<h2>Transcript</h2><ul>{segs or '<li><small>no speech detected</small></li>'}</ul>
<h2>Every second</h2>
<table><tr><th>t</th><th>frame</th><th>palette / mood</th><th>motion</th><th>loudness</th><th>camera</th><th>events</th><th>words</th></tr>{''.join(rows)}</table>
</body></html>"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("-o", "--out", default="analysis_out")
    ap.add_argument("--no-transcribe", action="store_true")
    ap.add_argument("--whisper-model", default="base")
    args = ap.parse_args()
    res = analyze(args.video, args.out, not args.no_transcribe, args.whisper_model, progress=lambda m: print("·", m))
    print(json.dumps(res["summary"], ensure_ascii=False, indent=2))
    print(f"report: {Path(args.out) / 'report.html'}")


if __name__ == "__main__":
    main()
