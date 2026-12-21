# ⚡ Anime Studio

A studio for **anime-style ads and captioned videos**, built for Arabic first and also handling French, English and Japanese.

| Mode | What it does |
|---|---|
| **✎ Caption Studio** | Upload any video. Speech is transcribed (Whisper), you paste your own script (e.g. an Arabic translation) and it is aligned to the speech automatically. You get animated word-by-word captions, a location tag (📍 عنابة), a call-to-action end card and a logo, then export to TikTok/Reels (9:16), Instagram (4:5), YouTube (16:9) or square. Optional **AI dub**: every line is re-voiced (ElevenLabs) in the speaker's voice, fitted into the original timing, with the old voices ducked. |
| **✦ Script → Video** | Paste a scene script (`المشهد 1 – غزو الأوراق` / `«…»` / `Hero: "…"`). The **director** classifies each scene (threat, problem, hero, fight, product, climax, revolution, finish) and builds shots with camera moves, anime FX, colour grades, SFX, music intensity, voices with **word-synced captions**, AI-art prompts set in your city, and a branded end card. |
| **◎ Analyzer** | Second-by-second breakdown of a reference video (shots, palette, motion, camera, loudness, speech), with a one-click remix into an editable storyboard. |
| **◆ Brand kit** | Name, tagline, call to action, accent colour, default city, product description and logo, reused everywhere. |

## Quick start

```bash
./install.sh                       # ffmpeg, fonts (Arabic/CJK), Python deps, Whisper model
export ELEVENLABS_API_KEY=...      # voices & dubbing (everything else works without it)
. .venv/bin/activate
uvicorn studio.server:app --port 8000
```

Then open http://localhost:8000.

To run it with Docker instead:

```bash
docker build -t anime-studio .
docker run -p 8000:8000 -e ELEVENLABS_API_KEY=... -v $PWD/workspace:/app/workspace anime-studio
```

## Command line

```bash
# Captions (+ dub) on an existing video, with your script
python -m studio.caption_studio video.mp4 -o out.mp4 --script templates/scripts/bistro_pos_annaba_ar.txt \
    --style pop --format 9:16_1080 --location "عنابة|ANNABA · ALGERIA" \
    --cta "Bistro POS|قوة جديدة لأعمالك|اطلب عرضك الآن" --dub

# Script -> storyboard -> video
python -m studio.director templates/scripts/bistro_pos_annaba_ar.txt -o proj/storyboard.json --format 9:16
python -m studio.render proj/storyboard.json -o ad.mp4            # add --preview for a fast draft

# Reference analysis
python -m studio.analyze ref.mp4 -o analysis/
```

## Caption styles

| Style | Look |
|---|---|
| `pop` | words appear one by one, dark rounded box grows with them, keywords highlighted |
| `karaoke` | full line, the spoken word lights up and scales |
| `impact` | big bold 1–3 word chunks with a heavy outline (TikTok/Reels) |
| `classic` | cinema subtitle with outline and shadow |
| `neon` | glowing text |
| `boxed` | each word in its own coloured pill |

Wrap words in `[brackets]` to highlight them. Each speaker gets a colour (villain red, hero gold). Arabic is shaped and ordered right to left, punctuation lands on the correct side, and mixed lines such as `قوة Bistro POS` keep the Latin words in order.

## Script format

```
المشهد 1 – غزو الأوراق
«سأسيطر على مدينة عنابة بفوضى الأوراق!»
المشهد 6 – الشكل النهائي للوحش
* الوحش: «لن أسمح بانتهاء عصر الورق!»
* البطل: «لقد انتهى زمن الفوضى الورقية!»
```

French (`Scène 2 – …`, `Le héros : « … »`) and English (`Scene 3 - …`, `Hero: "…"`) work the same way.

Lines without a speaker are assigned one from the scene's story beat: invasion → villain, restaurant nightmare → owner, product → hero, and so on.

**Aligning your script to someone else's speech.** Your lines are matched to the transcribed speech segments by dynamic programming. A long line can span several segments, and a two-sentence line is split across the segments it covers.

## Making the art

Rendered shots without art use painted placeholders, so you can review timing, voices, captions and music first. For final quality:

1. Open **AI art prompts** (`prompts.md`). There is one prompt per shot, with the anime style, the character look and the city landmarks (e.g. Annaba's Cours de la Révolution and Saint Augustine basilica).
2. Generate stills or 2–5 s clips with any AI image or video model (Higgsfield, Kling, Seedance, Midjourney…).
3. Click each shot's thumbnail to drop the result in, then render. Camera moves, FX, grading, voices, captions and music are added on top.

## Architecture

```
studio/text.py           multilingual word sprites (raqm RTL shaping, font fallback, word-level bidi)
studio/captions.py       caption styles, word timing, overlays (location, logo, lower third, title, CTA, progress), SRT/VTT
studio/script.py         scene-script parser (ar/fr/en) + DP alignment of lines to speech
studio/caption_studio.py transcription (faster-whisper), roles, auto-highlight, CLI
studio/dub.py            AI dub: timed TTS per line, time-fit (atempo), ducking
studio/pipeline.py       reframe (9:16, 4:5, 1:1, 16:9) + compositing + encode
studio/director.py       story beats, locations, cast, brand kit → storyboard
studio/render.py         storyboard → frames (camera, FX, grade) + voices/SFX/score → MP4
studio/fx.py, audio.py   anime FX, synthesized SFX, procedural score, mixer, ElevenLabs TTS with timestamps
studio/analyze.py        second-by-second analyzer + HTML report
studio/server.py         FastAPI app;  studio/static/index.html  UI
tests/                   pytest suite (offline)
```

Run the tests with `python -m pytest`.
