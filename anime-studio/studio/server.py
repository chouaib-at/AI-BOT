"""Anime Studio — web app.

    uvicorn studio.server:app --port 8000      then open http://localhost:8000

Modes
  * Caption Studio : any video -> transcript -> your script -> animated captions, overlays, dub, export
  * Script → Video : scene script + brand kit -> storyboard -> voices, FX, music, captions -> MP4
  * Analyzer       : reference video -> second-by-second report -> remix storyboard
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import threading
import time
import traceback
import uuid
from pathlib import Path

import cv2
import numpy as np
from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from . import analyze as analyzer
from . import captions as cp
from . import director
from . import render as renderer
from . import script as sc
from . import storyboard as sbmod
from .media import ffprobe

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "workspace"
TEMPLATES = ROOT / "templates"
WORK.mkdir(exist_ok=True)
BRAND_FILE = WORK / "brand.json"

app = FastAPI(title="Anime Studio")
app.mount("/files", StaticFiles(directory=WORK), name="files")
JOBS: dict[str, dict] = {}
LOCK = threading.Lock()


# --------------------------------------------------------------------------- helpers


def _safe(name: str) -> str:
    keep = "".join(c for c in Path(name).name if c.isalnum() or c in "._-")
    return keep or "file"


def _pdir(pid: str) -> Path:
    d = WORK / _safe(pid)
    if not (d / "project.json").exists():
        raise HTTPException(404, "project not found")
    return d


def load(pid: str) -> dict:
    return json.loads((_pdir(pid) / "project.json").read_text(encoding="utf-8"))


def save(p: dict) -> dict:
    p["updated"] = time.time()
    d = WORK / p["id"]
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "project.json.tmp"
    tmp.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / "project.json")
    return p


def new_project(kind: str, name: str) -> dict:
    pid = uuid.uuid4().hex[:8]
    (WORK / pid / "assets").mkdir(parents=True)
    return save({"id": pid, "kind": kind, "name": name, "created": time.time(), "renders": []})


def brand() -> dict:
    if BRAND_FILE.exists():
        return {**director.DEFAULT_BRAND, **json.loads(BRAND_FILE.read_text(encoding="utf-8"))}
    return dict(director.DEFAULT_BRAND)


def _job(kind: str, pid: str) -> dict:
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "kind": kind, "project": pid, "status": "running", "progress": 0.0, "log": [],
                 "started": time.time()}
    return JOBS[jid]


def _run(job: dict, fn):
    def target():
        try:
            job["result"] = fn()
            job["status"], job["progress"] = "done", 1.0
        except Exception as e:  # noqa: BLE001
            job["status"], job["error"] = "error", str(e)
            job["log"].append(traceback.format_exc()[-1500:])
        job["finished"] = time.time()
    threading.Thread(target=target, daemon=True).start()


def _thumb(video: Path, out: Path, t: float = 1.0):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                    "-vf", "scale=480:-2", "-q:v", "4", str(out)], check=False)


async def _save_upload(file: UploadFile, dest: Path):
    with open(dest, "wb") as f:
        while chunk := await file.read(1 << 20):
            f.write(chunk)


# --------------------------------------------------------------------------- pages & meta


@app.get("/", response_class=HTMLResponse)
def index():
    return (ROOT / "studio" / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/api/meta")
def meta():
    from .pipeline import EXPORT_PRESETS, FORMATS
    return {
        "caption_styles": {k: v["label"] for k, v in cp.STYLES.items()},
        "formats": list(FORMATS), "export_presets": {k: v["label"] for k, v in EXPORT_PRESETS.items()},
        "locations": {k: {"ar": v["ar"], "label": v["label"]} for k, v in director.LOCATIONS.items()},
        "visual_styles": [k for k in director.STYLE_PREFIX if not k.endswith("_vertical")],
        "roles": list(director.DEFAULT_CAST), "beats": list(director.BEATS),
        "voice_models": ["eleven_multilingual_v2", "eleven_v3", "eleven_turbo_v2_5", "eleven_flash_v2_5"],
        "templates": [p.stem for p in sorted(TEMPLATES.glob("*.json"))],
        "examples": [p.name for p in sorted((TEMPLATES / "scripts").glob("*.txt"))] if (TEMPLATES / "scripts").exists() else [],
    }


@app.get("/api/examples/{name}")
def example(name: str):
    p = TEMPLATES / "scripts" / _safe(name)
    if not p.exists():
        raise HTTPException(404)
    return {"text": p.read_text(encoding="utf-8")}


@app.get("/api/brand")
def get_brand():
    return brand()


@app.put("/api/brand")
def put_brand(b: dict = Body(...)):
    allowed = set(director.DEFAULT_BRAND) | {"location_scene", "cast"}
    BRAND_FILE.write_text(json.dumps({k: v for k, v in b.items() if k in allowed}, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    return brand()


@app.post("/api/brand/logo")
async def brand_logo(file: UploadFile = File(...)):
    d = WORK / "brand"
    d.mkdir(exist_ok=True)
    name = "logo" + (Path(file.filename or "logo.png").suffix or ".png")
    await _save_upload(file, d / name)
    b = brand()
    b["logo"] = f"../brand/{name}"
    put_brand(b)
    return {"logo": f"/files/brand/{name}"}


# --------------------------------------------------------------------------- projects


@app.get("/api/projects")
def list_projects():
    out = []
    for f in WORK.glob("*/project.json"):
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        out.append({k: p.get(k) for k in ("id", "kind", "name", "created", "updated", "thumb", "duration")}
                   | {"renders": len(p.get("renders", []))})
    return sorted(out, key=lambda p: -(p.get("updated") or 0))


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    return load(pid)


@app.put("/api/projects/{pid}")
def put_project(pid: str, patch: dict = Body(...)):
    p = load(pid)
    for k in ("name", "cues", "style", "style_overrides", "overlays", "format", "reframe", "storyboard", "dub",
              "export", "script", "settings", "focus_x"):
        if k in patch:
            p[k] = patch[k]
    if p["kind"] == "generate" and "storyboard" in patch:
        (WORK / pid / "storyboard.json").write_text(json.dumps(p["storyboard"], ensure_ascii=False, indent=1),
                                                     encoding="utf-8")
        (WORK / pid / "prompts.md").write_text(sbmod.prompts_markdown(p["storyboard"]), encoding="utf-8")
    return save(p)


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    shutil.rmtree(_pdir(pid))
    return {"ok": True}


@app.post("/api/projects/{pid}/assets")
async def upload_asset(pid: str, file: UploadFile = File(...)):
    d = _pdir(pid)
    name = f"{uuid.uuid4().hex[:6]}_{_safe(file.filename or 'asset')}"
    await _save_upload(file, d / "assets" / name)
    return {"path": f"assets/{name}", "url": f"/files/{pid}/assets/{name}"}


# --------------------------------------------------------------------------- caption studio


@app.post("/api/caption")
async def caption_new(file: UploadFile = File(...), whisper: str = "small", language: str | None = None):
    p = new_project("caption", Path(file.filename or "video").stem[:60])
    d = WORK / p["id"]
    src = d / f"source{Path(file.filename or 'v.mp4').suffix or '.mp4'}"
    await _save_upload(file, src)
    m = ffprobe(str(src))
    _thumb(src, d / "thumb.jpg", min(1.5, m["duration"] / 2))
    b = brand()
    p.update(source=src.name, duration=m["duration"], width=m["width"], height=m["height"], thumb=f"/files/{p['id']}/thumb.jpg",
             style="pop", style_overrides={"highlight": b["accent"]}, format="source", reframe="fit_blur", focus_x=0.5,
             overlays=[], cues=[], dub={"enabled": False, "model": "eleven_multilingual_v2"}, export="original")
    save(p)
    job = _job("transcribe", p["id"])

    def work():
        from .caption_studio import transcribe_video
        job["log"].append(f"transcribing with whisper-{whisper} (first run downloads the model)")
        tr = transcribe_video(str(src), whisper, language)
        q = load(p["id"])
        q["language"] = tr["language"]
        q["transcript"] = [{k: v for k, v in c.items() if k != "_words"} for c in tr["cues"]]
        q["words"] = [w for c in tr["cues"] for w in c.get("_words", [])]
        q["cues"] = [dict(c) for c in q["transcript"]]
        save(q)
        job["log"].append(f"{len(q['cues'])} speech segments, language: {tr['language']}")
        return {"project": p["id"]}

    _run(job, work)
    return {"project": p["id"], "job": job["id"]}


@app.post("/api/projects/{pid}/script")
def apply_script(pid: str, body: dict = Body(...)):
    """Map a pasted script onto the speech segments (keeps timings, replaces text)."""
    from .caption_studio import assign_roles, auto_highlight
    p = load(pid)
    text = body.get("text", "")
    lines = sc.script_lines(text)
    if not lines:
        lines = [{"text": ln.strip(), "role": None} for ln in text.splitlines() if ln.strip()]
    base = p.get("transcript") or p.get("cues") or []
    cues = sc.map_lines_to_cues(assign_roles(lines), base)
    if body.get("highlight", True):
        cues = auto_highlight(cues)
    p["cues"], p["script"] = cues, text
    save(p)
    return {"cues": cues, "lines": len(lines)}


@app.post("/api/projects/{pid}/resegment")
def resegment(pid: str, body: dict = Body(default={})):
    p = load(pid)
    words = p.get("words") or []
    if not words:
        raise HTTPException(400, "no word timings")
    p["cues"] = cp.segment_words(words, int(body.get("max_chars", 42)), float(body.get("max_dur", 3.6)))
    save(p)
    return {"cues": p["cues"]}


def _source_frame(d: Path, p: dict, t: float) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(d / p["source"]),
                          "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True).stdout
    w, h = p["width"], p["height"]
    if len(raw) < w * h * 3:
        return np.zeros((h, w, 3), np.uint8)
    return np.frombuffer(raw[: w * h * 3], np.uint8).reshape(h, w, 3)


@app.post("/api/projects/{pid}/frame")
def preview_frame(pid: str, body: dict = Body(...)):
    """Live preview: one composited frame at time t with the current (unsaved) settings."""
    from .pipeline import EXPORT_PRESETS, default_caption_y, reframe, target_size
    d = _pdir(pid)
    p = {**load(pid), **{k: v for k, v in body.items() if k != "t"}}
    t = float(body.get("t", 1.0))
    fmt = p.get("format") or EXPORT_PRESETS.get(p.get("export", "original"), {}).get("format", "source")
    W, H = target_size(fmt, p["width"], p["height"])
    f = reframe(_source_frame(d, p, t), W, H, p.get("reframe", "fit_blur"), float(p.get("focus_x", 0.5)))
    f = f.astype(np.float32) / 255
    ov = dict(p.get("style_overrides") or {})
    dy = default_caption_y(p["width"], p["height"], W, H, p.get("reframe", "fit_blur"))
    if dy and "y" not in ov:
        ov["y"] = dy
    cp.OverlayTrack(p.get("overlays") or [], W, H, d, p.get("duration", 0)).draw(f, t)
    cp.CaptionTrack(p.get("cues") or [], W, H, p.get("style", "pop"), ov).draw(f, t)
    img = (np.clip(f, 0, 1) * 255).astype(np.uint8)
    scale = 720 / max(W, H)
    if scale < 1:
        img = cv2.resize(img, (int(W * scale), int(H * scale)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 86])
    return Response(buf.tobytes(), media_type="image/jpeg")


@app.post("/api/projects/{pid}/export")
def export_caption(pid: str, body: dict = Body(default={})):
    from .pipeline import EXPORT_PRESETS, process_video
    p = load(pid)
    d = WORK / pid
    preset = body.get("preset") or p.get("export") or "original"
    fmt = body.get("format") or EXPORT_PRESETS.get(preset, {}).get("format", p.get("format", "source"))
    job = _job("export", pid)
    name = f"export_{preset}_{uuid.uuid4().hex[:5]}"

    def work():
        cues = p.get("cues") or []
        audio_path = None
        if (p.get("dub") or {}).get("enabled"):
            from .dub import dub
            job["log"].append("dubbing lines with AI voices")
            audio_path = str(d / f"{name}.dub.wav")
            cues = dub(str(d / p["source"]), cues, audio_path, (p.get("dub") or {}).get("cast"),
                       (p.get("dub") or {}).get("model", "eleven_multilingual_v2"),
                       log=lambda m: job["log"].append(m))
        job["log"].append(f"rendering {fmt}")
        ov = dict(p.get("style_overrides") or {})
        process_video(str(d / p["source"]), str(d / f"{name}.mp4"), cues, p.get("style", "pop"), ov,
                      p.get("overlays") or [], fmt, p.get("reframe", "fit_blur"), float(p.get("focus_x", 0.5)),
                      base=d, crf=EXPORT_PRESETS.get(preset, {}).get("crf", 19), audio_path=audio_path,
                      progress=lambda x: job.__setitem__("progress", round(x, 3)))
        (d / f"{name}.srt").write_text(cp.to_srt(cues), encoding="utf-8")
        (d / f"{name}.vtt").write_text(cp.to_vtt(cues), encoding="utf-8")
        q = load(pid)
        entry = {"video": f"/files/{pid}/{name}.mp4", "srt": f"/files/{pid}/{name}.srt",
                 "vtt": f"/files/{pid}/{name}.vtt", "preset": preset, "at": time.time()}
        q.setdefault("renders", []).insert(0, entry)
        save(q)
        return entry

    _run(job, work)
    return {"job": job["id"]}


# --------------------------------------------------------------------------- script -> video


@app.post("/api/generate")
def generate_new(body: dict = Body(...)):
    text = body.get("script", "").strip()
    if not text:
        raise HTTPException(400, "script is empty")
    b = {**brand(), **(body.get("brand") or {})}
    from . import brief as bfm, cinema
    if bfm.is_brief(text):
        sb = cinema.build(text, b, body.get("format", "16:9"), body.get("captions", "pop"),
                          voice_model=body.get("voice_model", "eleven_multilingual_v2"))
        p = new_project("generate", body.get("name") or sb.get("title") or "Film")
        p.update(script=text, storyboard=sb, thumb=None)
        save(p)
        put_project(p["id"], {"storyboard": sb})
        return load(p["id"])
    sb = director.direct(text, b, body.get("format", "16:9"), body.get("visual", "anime"),
                         body.get("captions", "pop"), body.get("voice_model", "eleven_multilingual_v2"),
                         inserts=body.get("inserts", True))
    if b.get("logo") and str(b["logo"]).startswith("../brand/"):
        for o in sb["overlays"]:
            if o.get("type") == "logo":
                o["image"] = b["logo"]
    p = new_project("generate", body.get("name") or b.get("name", "Anime ad"))
    p.update(script=text, storyboard=sb, thumb=None)
    save(p)
    put_project(p["id"], {"storyboard": sb})
    return load(p["id"])


@app.post("/api/projects/{pid}/render")
def render_generate(pid: str, body: dict = Body(default={})):
    p = load(pid)
    d = WORK / pid
    sb = p.get("storyboard") or {}
    if not sb.get("shots"):
        raise HTTPException(400, "storyboard has no shots")
    preview = bool(body.get("preview", True))
    job = _job("render", pid)
    name = f"render_{uuid.uuid4().hex[:6]}{'_preview' if preview else ''}"

    def work():
        renderer.render(json.loads(json.dumps(sb)), str(d / f"{name}.mp4"), d, preview, body.get("audio", True),
                        log=lambda m: job["log"].append(str(m)),
                        progress=lambda x: job.__setitem__("progress", round(x, 3)))
        _thumb(d / f"{name}.mp4", d / "thumb.jpg", 3.0)
        q = load(pid)
        entry = {"video": f"/files/{pid}/{name}.mp4", "preview": preview, "at": time.time()}
        q.setdefault("renders", []).insert(0, entry)
        q["thumb"] = f"/files/{pid}/thumb.jpg?{int(time.time())}"
        save(q)
        return entry

    _run(job, work)
    return {"job": job["id"]}


# --------------------------------------------------------------------------- analyzer


@app.post("/api/analyze")
async def analyze_new(file: UploadFile = File(...), transcribe: bool = True):
    p = new_project("analyze", Path(file.filename or "reference").stem[:60])
    d = WORK / p["id"]
    src = d / f"reference{Path(file.filename or 'v.mp4').suffix or '.mp4'}"
    await _save_upload(file, src)
    _thumb(src, d / "thumb.jpg", 1.0)
    p.update(source=src.name, thumb=f"/files/{p['id']}/thumb.jpg")
    save(p)
    job = _job("analyze", p["id"])

    def work():
        res = analyzer.analyze(str(src), str(d / "analysis"), transcribe, progress=lambda m: job["log"].append(m))
        sb = sbmod.from_analysis(res, str(src), str(d), True)
        q = load(p["id"])
        q.update(report=f"/files/{p['id']}/analysis/report.html", summary=res["summary"], storyboard=sb,
                 duration=res["meta"]["duration"])
        save(q)
        return {"project": p["id"]}

    _run(job, work)
    return {"project": p["id"], "job": job["id"]}


@app.post("/api/projects/{pid}/remix")
def remix(pid: str):
    """Turn an analyzed reference into an editable generate-project (re-uses its frames)."""
    p = load(pid)
    if not p.get("storyboard"):
        raise HTTPException(400, "analyze first")
    q = new_project("generate", f"Remix · {p['name']}")
    src, dst = WORK / pid, WORK / q["id"]
    if (src / "frames").exists():
        shutil.copytree(src / "frames", dst / "frames")
    q.update(storyboard=p["storyboard"], thumb=p.get("thumb"))
    save(q)
    put_project(q["id"], {"storyboard": p["storyboard"]})
    return load(q["id"])


# --------------------------------------------------------------------------- jobs


@app.get("/api/jobs/{jid}")
def job_status(jid: str):
    if jid not in JOBS:
        raise HTTPException(404, "job not found")
    j = dict(JOBS[jid])
    j["log"] = j["log"][-14:]
    return j


@app.get("/api/jobs")
def jobs():
    return sorted(({k: v for k, v in j.items() if k != "log"} for j in JOBS.values()), key=lambda j: -j["started"])[:30]
