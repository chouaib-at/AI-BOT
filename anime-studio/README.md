# ⚡ Anime Studio

Analyze an anime ad second by second, then generate new anime-style videos from a storyboard.

```
reference.mp4 ──► ANALYZE ──► per-second report + shot list + transcript
                     │
                     ▼
               STORYBOARD (JSON, editable in the web UI)
   shots · durations · camera moves · FX · grades · voice lines · SFX · prompts
                     │      ▲
                     │      └── your art: AI images / AI video clips / placeholders
                     ▼
                  RENDER ──► MP4 (1080p/720p, 16:9 or 9:16) with voices, SFX and music
```

## Install

```bash
./install.sh
```

This installs ffmpeg, Noto CJK fonts (for Japanese and Chinese subtitles), a Python venv with OpenCV, PySceneDetect, faster-whisper, FastAPI and NumPy, plus the Whisper `base` model.

Character voices use ElevenLabs. Set `ELEVENLABS_API_KEY`. Without it, videos still render, just without voices.

## Run the web app

```bash
. .venv/bin/activate
uvicorn studio.server:app --port 8000
```

Then open http://localhost:8000. You have two ways to start:

1. **Drop a reference video.** You get:
   - a second-by-second report: thumbnail, colour palette and mood, motion energy, loudness, camera move, flashes, cuts and spoken words for every second
   - an auto-built storyboard with one card per detected shot
2. **Start from a template.** `Hero vs Villain`: a 17-shot brand ad with the same story formula as the reference.

Edit any shot (camera, FX, grade, transition, shake, speaker and line, subtitle, SFX). Click a thumbnail to drop in your own image or AI video clip. Then use **Quick preview** (half resolution) or **Render full quality**.

## Command line

```bash
python -m studio.analyze ref.mp4 -o out/                       # report.html + analysis.json
python -m studio.storyboard out/analysis.json ref.mp4 -o proj/  # storyboard.json + frames + prompts.md
python -m studio.render proj/storyboard.json -o video.mp4       # add --preview for a fast draft
python -m studio.render templates/hero_vs_villain_ad.json -o ad.mp4
```

## Storyboard format

```jsonc
{
  "width": 1280, "height": 720, "fps": 24,
  "style": {"grade": "inferno", "subtitles": true, "bloom": true, "vignette": true, "grain": 0.02},
  "cast": {"hero": {"voice_id": "IKne3meq5aSn9XLyUdCD", "look": "golden armored mecha"}},
  "music": {"procedural": "epic", "bpm": 96},          // or {"file": "assets/track.mp3"}
  "shots": [{
    "duration": 2.0,                                   // or "auto" = fit the voice line
    "image": "assets/hero.png",                        // or "video": "assets/clip.mp4", or neither = placeholder
    "prompt": "golden mecha hero in a sunburst",       // exported to prompts.md for AI art
    "camera": {"move": "push", "amount": 0.2, "ease": "snap"},
    "shake": {"amount": 0.02, "decay": true},
    "grade": "gold",
    "fx": ["glow", "speedlines", {"type": "impact", "at": 0.1, "frames": 2}, {"type": "shockwave", "at": 0.05}],
    "transition": "flash",
    "line": {"who": "hero", "text": "この町は俺が守る！", "subtitle": "I will protect this city!", "at": 0.3},
    "sfx": [{"type": "boom", "at": 0.0}],
    "text": {"content": "YOUR BRAND", "style": "title", "at": 0.6},
    "logo": {"image": "assets/logo.png", "at": 0.5},
    "intensity": 0.9                                   // drives the music: drums and strings
  }]
}
```

| Option | Values |
|---|---|
| camera.move | `static` `zoom_in` `zoom_out` `push` `pan_left` `pan_right` `tilt_up` `tilt_down` `crane_up` `dutch` |
| camera.ease | `linear` `in` `out` `inout` `snap` |
| grade | `none` `inferno` `gold` `dusk` `night` `dream` |
| fx | `lightning` `speedlines` `embers` `aura` `glow` `shockwave` `impact` `flash` |
| transition | `cut` `flash` `fade` `crossfade` |
| sfx | `whoosh` `impact`/`punch` `boom` `thunder` `riser` `shimmer`/`power_up` `beam` `glass` |
| text.style | `title` `logo` `tagline` `subtitle` |

## Getting real anime art

The renderer animates whatever you give it. For results like the reference:

1. Open `prompts.md` in the project. It has one prompt per shot, with the style prefix and character look included.
2. Generate a still (or a 2–5 s clip) for each shot with an AI model such as Higgsfield, Kling, Seedance or Midjourney.
3. Drop each result on its shot in the UI, or set `image` / `video` in the JSON.
4. Render. The camera moves, FX, grading, voices, SFX, music and subtitles are added on top.

Shots without art render as painted placeholders, so you can check timing and sound first.

## Layout

```
studio/analyze.py     second-by-second analysis (OpenCV, PySceneDetect, Whisper) + HTML report
studio/storyboard.py  analysis → storyboard, prompts.md
studio/render.py      storyboard → frames → ffmpeg
studio/fx.py          camera, grading, lightning, speed lines, shockwave, impact frames, text
studio/audio.py       ElevenLabs TTS, synthesized SFX, procedural score, ducking mix
studio/server.py      FastAPI app + jobs;  studio/static/index.html  UI
templates/            starter storyboards
analysis/             breakdown of the reference ad
```
