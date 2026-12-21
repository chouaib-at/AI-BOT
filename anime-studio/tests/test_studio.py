"""Core tests (offline: no TTS / Whisper network calls)."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from studio import captions as cp
from studio import director
from studio import script as sc
from studio import text as tx
from studio.pipeline import default_caption_y, reframe, target_size

ROOT = Path(__file__).resolve().parent.parent
AR_SCRIPT = (ROOT / "templates" / "scripts" / "bistro_pos_annaba_ar.txt").read_text(encoding="utf-8")
FR_SCRIPT = (ROOT / "templates" / "scripts" / "bistro_pos_fr.txt").read_text(encoding="utf-8")


# ---------------------------------------------------------------- script parsing

def test_parse_arabic_scene_script():
    scenes = sc.parse_script(AR_SCRIPT)
    assert len(scenes) == 8
    assert scenes[0]["title"] == "غزو الأوراق"
    assert scenes[0]["lines"][0]["text"] == "سأسيطر على مدينة عنابة بفوضى الأوراق!"
    six = scenes[5]["lines"]
    assert [l["role"] for l in six] == ["villain", "hero"]
    assert len(sc.script_lines(AR_SCRIPT)) == 9


def test_parse_french_speakers():
    lines = sc.script_lines(FR_SCRIPT)
    assert lines[0]["role"] == "villain" and lines[1]["role"] == "civilian" and lines[2]["role"] == "hero"
    assert lines[0]["text"].startswith("Je vais plonger Annaba")


def test_alignment_merges_long_line_and_splits_clauses():
    segs = [(3.31, 6.49), (7.71, 10.43), (13.0, 14.86), (17.14, 19.3), (21.16, 24.76), (24.76, 27.08),
            (29.39, 31.29), (31.29, 32.73), (32.73, 34.67), (39.36, 40.34)]
    cues = [{"start": a, "end": b, "text": str(i)} for i, (a, b) in enumerate(segs, 1)]
    out = sc.map_lines_to_cues(sc.script_lines(AR_SCRIPT), cues)
    assert len(out) == 10
    assert out[4]["text"].endswith("المبيعات...") and out[5]["text"] == "كل شيء في نظام واحد!"
    assert out[-1]["text"] == "هذه نهايتك!" and out[-1]["start"] == 39.36


def test_alignment_more_lines_than_cues():
    cues = [{"start": 0, "end": 4, "text": "a"}]
    out = sc.map_lines_to_cues([{"text": "one"}, {"text": "two"}], cues)
    assert len(out) == 2 and out[0]["end"] <= out[1]["start"]


# ---------------------------------------------------------------- text engine

def test_rtl_detection_and_markup():
    assert tx.is_rtl_text("قوة Bistro POS")
    assert not tx.is_rtl_text("Bistro POS قوة")
    plain, hl = tx.parse_markup("سأحمي [أعمال هذه] المدينة")
    assert plain == "سأحمي أعمال هذه المدينة" and hl == {1, 2}


def test_cjk_tokenize_groups_characters():
    units = tx.tokenize("この街は俺が守る！")
    assert len(units) >= 3 and units[-1].endswith("！")


def test_layout_rtl_order_right_to_left():
    lay = tx.layout_text("واحد اثنان ثلاثة", 40, 2000)
    xs = {s.text: s.x for s in lay.sprites}
    assert xs["واحد"] > xs["اثنان"] > xs["ثلاثة"]  # first word rightmost


def test_layout_keeps_latin_run_order_inside_arabic():
    lay = tx.layout_text("قوة Bistro POS اليوم", 40, 2000)
    xs = {s.text: s.x for s in lay.sprites}
    assert xs["Bistro"] < xs["POS"]  # LTR run keeps its own order
    assert xs["قوة"] > xs["POS"] > xs["اليوم"]


# ---------------------------------------------------------------- captions & overlays

@pytest.mark.parametrize("style", list(cp.STYLES))
def test_caption_styles_draw(style):
    f = np.zeros((360, 640, 3), np.float32)
    tr = cp.CaptionTrack([{"start": 0, "end": 3, "text": "سأسيطر على مدينة [عنابة!]"},
                          {"start": 3, "end": 5, "text": "Tout dans [un seul système] !"}], 640, 360, style)
    tr.draw(f, 1.8)
    tr.draw(f, 4.5)
    assert f.max() > 0.5


def test_overlays_draw():
    f = np.full((360, 640, 3), 0.5, np.float32)
    ov = cp.OverlayTrack([{"type": "location", "title": "عنابة", "subtitle": "ANNABA · ALGERIA", "start": 0, "end": 3},
                          {"type": "cta", "title": "Bistro POS", "subtitle": "قوة جديدة", "button": "اطلب الآن", "start": 0, "end": 3},
                          {"type": "lower_third", "title": "Chef", "subtitle": "Annaba", "start": 0, "end": 3},
                          {"type": "title", "text": "BIG", "start": 0, "end": 3},
                          {"type": "progress", "start": 0, "end": 3}], 640, 360, duration=3)
    before = f.copy()
    ov.draw(f, 1.5)
    assert np.abs(f - before).mean() > 0.01


def test_segment_and_srt():
    words = [{"word": w, "start": i * 0.4, "end": i * 0.4 + 0.3} for i, w in enumerate("hello there this is a test. next one".split())]
    cues = cp.segment_words(words, max_chars=20)
    assert len(cues) >= 2
    srt = cp.to_srt([{"start": 0, "end": 1.5, "text": "سأحمي [المدينة!]"}])
    assert "00:00:00,000 --> 00:00:01,500" in srt and "[" not in srt


def test_timing_uses_word_alignment():
    cue = {"start": 0, "end": 2, "text": "a b", "words": [{"start": 0.1, "end": 0.5}, {"start": 0.9, "end": 1.2}]}
    assert cp.cue_unit_times(cue, ["a", "b"])[1] == (0.9, 1.2)


# ---------------------------------------------------------------- director

def test_director_beats_and_roles():
    sb = director.direct(AR_SCRIPT, {"location": "annaba"})
    beats = [s["beat"] for s in sb["shots"] if s.get("line") and s["id"] != "end_card"]
    assert beats[0] == "threat" and "product" in beats and beats[-1] == "finish"
    who = [s["line"]["who"] for s in sb["shots"] if s.get("line") and s["id"] != "end_card"]
    assert who[:3] == ["villain", "civilian", "hero"]
    assert sb["overlays"][0]["type"] == "location" and sb["overlays"][0]["title"] == "عنابة"
    assert all("Annaba" in s["prompt"] for s in sb["shots"])


def test_director_vertical_format():
    sb = director.direct(FR_SCRIPT, None, fmt="9:16")
    assert (sb["width"], sb["height"]) == (720, 1280)


# ---------------------------------------------------------------- pipeline / render

def test_reframe_and_caption_position():
    f = np.zeros((480, 848, 3), np.uint8)
    assert reframe(f, 1080, 1920).shape == (1920, 1080, 3)
    assert reframe(f, 1080, 1080, "crop").shape == (1080, 1080, 3)
    assert target_size("source", 848, 480) == (1272, 720)
    assert 0.7 < default_caption_y(848, 480, 1080, 1920) < 0.8
    assert default_caption_y(848, 480, 1280, 720) is None


def test_render_storyboard_without_audio(tmp_path):
    from studio.render import render
    sb = director.direct('Scene 1 - Attack\nVillain: "Paper rules!"', {"location": "annaba"}, inserts=False)
    for s in sb["shots"]:
        s["duration"] = 0.6
    out = tmp_path / "t.mp4"
    render(sb, str(out), tmp_path, preview=True, with_audio=False, log=lambda *_: None)
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_format", "-of", "json", str(out)],
                                      capture_output=True, text=True).stdout)
    assert float(probe["format"]["duration"]) > 1.0


# ---------------------------------------------------------------- API

def test_api_generate_and_update(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from studio import server
    monkeypatch.setattr(server, "WORK", tmp_path)
    monkeypatch.setattr(server, "BRAND_FILE", tmp_path / "brand.json")
    c = TestClient(server.app)
    assert "pop" in c.get("/api/meta").json()["caption_styles"]
    p = c.post("/api/generate", json={"script": AR_SCRIPT, "format": "16:9"}).json()
    assert p["kind"] == "generate" and len(p["storyboard"]["shots"]) > 9
    r = c.put(f"/api/projects/{p['id']}", json={"name": "Renamed"}).json()
    assert r["name"] == "Renamed"
    assert any(x["id"] == p["id"] for x in c.get("/api/projects").json())
    b = c.put("/api/brand", json={"name": "X", "accent": "#00ff00"}).json()
    assert b["name"] == "X" and b["accent"] == "#00ff00"
