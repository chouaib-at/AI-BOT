"""Anime Studio web app.

    uvicorn studio.server:app --port 8000      (then open http://localhost:8000)

Flow: upload a reference video -> second-by-second analysis -> auto storyboard
-> edit shots / swap in your own images or AI clips -> render MP4.
"""
from __future__ import annotations

import json
import shutil
import threading
import traceback
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import analyze as analyzer
from . import render as renderer
from . import storyboard as sbmod

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "workspace"
TEMPLATES = ROOT / "templates"
WORK.mkdir(exist_ok=True)

app = FastAPI(title="Anime Studio")
app.mount("/files", StaticFiles(directory=WORK), name="files")
JOBS: dict[str, dict] = {}


def _job(kind: str, project: str) -> dict:
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "kind": kind, "project": project, "status": "running", "progress": 0.0, "log": []}
    return JOBS[jid]


def _run(job: dict, fn):
    def target():
        try:
            job["result"] = fn()
            job["status"], job["progress"] = "done", 1.0
        except Exception as e:  # noqa: BLE001
            job["status"], job["error"] = "error", f"{e}"
            job["log"].append(traceback.format_exc())
    threading.Thread(target=target, daemon=True).start()


def _safe(name: str) -> str:
    keep = "".join(c for c in Path(name).name if c.isalnum() or c in "._-")
    return keep or "file"


def _project(pid: str) -> Path:
    p = WORK / _safe(pid)
    if not p.is_dir():
        raise HTTPException(404, "project not found")
    return p


@app.get("/", response_class=HTMLResponse)
def index():
    return (ROOT / "studio" / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/api/templates")
def templates():
    return [{"name": p.stem, "title": json.loads(p.read_text()).get("title", p.stem)} for p in sorted(TEMPLATES.glob("*.json"))]


@app.post("/api/projects")
def new_project(template: str | None = None):
    pid = uuid.uuid4().hex[:8]
    d = WORK / pid
    (d / "assets").mkdir(parents=True)
    if template:
        src = TEMPLATES / f"{_safe(template)}.json"
        if not src.exists():
            raise HTTPException(404, "template not found")
        shutil.copy(src, d / "storyboard.json")
    else:
        (d / "storyboard.json").write_text(json.dumps({"title": "Untitled", "width": 1280, "height": 720, "fps": 24,
                                                       "style": {"grade": "none"}, "shots": []}))
    return {"project": pid}


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    d = _project(pid)
    out = {"project": pid, "storyboard": json.loads((d / "storyboard.json").read_text())}
    if (d / "analysis" / "analysis.json").exists():
        out["analysis_report"] = f"/files/{pid}/analysis/report.html"
        out["analysis_summary"] = json.loads((d / "analysis" / "analysis.json").read_text())["summary"]
    renders = sorted(d.glob("render_*.mp4"))
    out["renders"] = [f"/files/{pid}/{r.name}" for r in renders]
    if (d / "prompts.md").exists():
        out["prompts"] = f"/files/{pid}/prompts.md"
    return out


@app.put("/api/projects/{pid}/storyboard")
def save_storyboard(pid: str, sb: dict):
    d = _project(pid)
    if not isinstance(sb.get("shots"), list):
        raise HTTPException(400, "storyboard needs a 'shots' list")
    (d / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False, indent=2))
    (d / "prompts.md").write_text(sbmod.prompts_markdown(sb), encoding="utf-8")
    return {"ok": True}


@app.post("/api/projects/{pid}/assets")
async def upload_asset(pid: str, file: UploadFile = File(...)):
    d = _project(pid)
    name = f"{uuid.uuid4().hex[:6]}_{_safe(file.filename or 'asset')}"
    with open(d / "assets" / name, "wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"path": f"assets/{name}", "url": f"/files/{pid}/assets/{name}"}


@app.post("/api/analyze")
async def analyze_video(file: UploadFile = File(...), transcribe: bool = True, use_frames: bool = True):
    pid = uuid.uuid4().hex[:8]
    d = WORK / pid
    (d / "assets").mkdir(parents=True)
    src = d / f"reference{Path(file.filename or 'video.mp4').suffix or '.mp4'}"
    with open(src, "wb") as f:
        shutil.copyfileobj(file.file, f)
    job = _job("analyze", pid)

    def work():
        res = analyzer.analyze(str(src), str(d / "analysis"), transcribe,
                               progress=lambda m: job["log"].append(m))
        job["log"].append("building storyboard from shots")
        sbmod.from_analysis(res, str(src), str(d), use_frames)
        return {"project": pid, "report": f"/files/{pid}/analysis/report.html", "summary": res["summary"]}

    _run(job, work)
    return {"job": job["id"], "project": pid}


class RenderReq(BaseModel):
    preview: bool = True
    audio: bool = True


@app.post("/api/projects/{pid}/render")
def render_project(pid: str, req: RenderReq):
    d = _project(pid)
    sb = json.loads((d / "storyboard.json").read_text())
    if not sb.get("shots"):
        raise HTTPException(400, "storyboard has no shots")
    job = _job("render", pid)
    name = f"render_{uuid.uuid4().hex[:6]}{'_preview' if req.preview else ''}.mp4"

    def work():
        renderer.render(sb, str(d / name), d, req.preview, req.audio,
                        log=lambda m: job["log"].append(str(m)),
                        progress=lambda p: job.__setitem__("progress", round(p, 3)))
        return {"video": f"/files/{pid}/{name}"}

    _run(job, work)
    return {"job": job["id"]}


@app.get("/api/jobs/{jid}")
def job_status(jid: str):
    if jid not in JOBS:
        raise HTTPException(404, "job not found")
    j = dict(JOBS[jid])
    j["log"] = j["log"][-12:]
    return j
