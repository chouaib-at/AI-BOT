---
name: anime-ad-video
description: Make a BISTRO ad in the style of an AI-animated anime comedy. Original anime characters act out a short sketch in a shop, with fast 2–2.5 s cuts, reaction shots, camera moves (push-ins, whip pans, shake), dubbed dialogue, speaker-labelled Arabic subtitles, real BISTRO screens as inserts and a real-logo packshot with a "DM us" CTA. Use when the user asks for an "anime" ad, a video "like this one" (the anime boutique reference), AI-generated character clips, or a sketch/skit ad built from AI video clips. Covers script, character sheets, generation prompts, voices, music, SFX and the final edit.
---

# Anime ad video (AI clips + local edit)

Pipeline: **script → original characters → keyframe + motion prompts → AI clips → voices → local
assembly** (camera moves, transitions, captions, real UI inserts, real logo, music ducking, loudness).
The reference this skill was built from is broken down in `reference/breakdown.md`; read it first.

Skill dir: `SK=.claude/skills/anime-ad-video` (in the AI-BOT repo).
Scripts: `cam3d.py` (3D camera) · `analyze_ref.sh` · `prompts.py` · `tts.py` · `music.py` · `sfx.py` · `assemble.py` (+ `textlayer.js`).

## Hard rules (BISTRO)
- **Ask before generating.** Say what you'll make (story, cast, length, features) and get a yes.
- **Original characters only.** Never Luffy, Nami, Naruto, Goku or any existing anime/cartoon character,
  costume or catchphrase, even "inspired". Same *art style* is fine. Describe each character so they
  are visibly different from famous ones (no straw hat + red vest, no orange-haired navigator, ...).
- **Only real features.** Confirmed for clothing: colours & sizes, automatic stock sync, web orders in
  the POS, low-stock alerts, own website on the same database. Do **not** show barcode scanning
  unless the user confirms it works now. Ask about anything else.
- **Real screens and the real logo.** AI models garble UI and logos. Screens are `ui` shots made from
  real screenshots. The logo is only ever the file `assets/bistro-wordmark.png` (from
  https://bistrodz.com/brand/bistro-wordmark.png), tinted, never redrawn or AI-generated. In AI
  prompts, screens are "plain glowing screen, no text" and there's no logo.
- CTA: **"📩 ابعثلنا رسالة في الخاص"** (DM), not WhatsApp. URL bistrodz.com. No real client names unless asked.
  Skander Phone is not a partner. Never name Ammar for Via Mercato.
- Dialogue in **Algerian Darija** unless the user asks otherwise. Format **9:16 1080×1920**, 24 fps.

## Step 1: questions (one AskUserQuestion round)
Niche/shop type · features to show · tone (comedy sketch / premium) · voices: ElevenLabs, the user's
own recording, or a mix · who generates the clips (see Step 4) · length (30–45 s recommended).

## Step 2: script (shots.json)
Copy `templates/shots.example.json` into a project folder (scratchpad, e.g. `$SCRATCH/anime_<name>/`)
and rewrite it. Follow the reference formula:
1. **Hook ≤ 1 s**: an outrageous line from the hero.
2. **Reaction ping-pong**: every line gets a reaction shot (shock / facepalm / wow).
3. The product arrives as the **fix for the chaos**; 2–3 **feature inserts** (`ui` shots), each with
   one owner line and followed by a wow reaction.
4. **Escalation → punchline** (rage close-up with `shake` + `flash`), then a quiet wide shot.
5. **End card**: tagline + CTA + URL, with a VO line.

Shots run 1.8–2.8 s (about 14–18 shots for 35–45 s). Lines must be short: about 2.2 words per second
of shot. Rate the script for the user (hook strength, clarity of the feature, punchline) before generating.

### shots.json fields
Top: `size`, `fps`, `accent`, `music`, `music_gain`, `highlight` (brand words in yellow), `style`
(art + setting for shot images), `art_style` (art only, for character sheets), `characters`
{key: {name, look}}, `speakers` {key: {label, color, voice_id, stability, style, speed}},
`subtitle` {size, margin_v, highlight_color}, `auto_sfx`.

Per shot:
- `id`, `type`: `clip` | `still` | `ui` | `endcard`; `src`; `dur`.
- Camera: `move` = `push` | `pull` | `crash` | `punch` | `pan_l` | `pan_r` | `tilt_up` | `tilt_down` | `none`,
  with `amount` (0.08), `focus` [x, y], `shake` (0.01–0.03).
- Transitions: `transition` = `cut` | `whip` | `flash` | `fade`; `out: "fade"`.
- Clip timing and look: `in` (trim start), `speed`, `reverse`, `grade` (ffmpeg filter).
- `lines`: [{who, text, at, dur, voice, say, show, gain, tts}].
  - `voice`: "vo/x.mp3", or {src, from, to} to cut from one long recording.
  - `say`: TTS spelling when it differs from the caption.
  - `show: false`: the line is heard but has no caption.
- `sfx`: [{src: "@whoosh.wav" | "sfx/x.wav", at, gain}]. Stock sounds: whoosh, whoosh_down, impact,
  hit, zoom, pop, ding, beep, cash, boing, sparkle, gasp. `auto_sfx` adds whoosh on whip, impact on
  flash, zoom on crash, hit on punch.
- `ui` shots: `device` = `monitor` | `phone` | `none`, `bg` (image or clip for a blurred backdrop), `crop` [x, y, w, h] fractions, `y`.
- `endcard`: `tagline`, `sub`, `cta`, `url`, `bg`, `logo_w`, `logo_y`, `logo_color`, `*_y`.
- Prompt fields (clips): `beat`, `cast`, `scene`, `camera`, `motion`, `camera_move`, `screen: true`.

A line's voice longer than its shot **stretches the shot** (the last frame holds), so voices always fit.

## Step 3: characters + prompts
`python3 $SK/scripts/prompts.py PROJECT` → `prompts.md` / `prompts.json`:
- a character turnaround sheet per character (make these first, then reuse them as references in every shot);
- per shot: start-image prompt, motion prompt, negative prompt, save-as name.

## Step 4: generate the clips (three routes)
- **A. Higgsfield MCP connected** (check with ToolSearch "higgsfield"): get the user's OK on cost
  first (estimate tools). Steps:
  1. Generate the character sheets with `generate_image`.
  2. Generate each start image with the sheets as references; check every image (on-model, no text).
  3. Animate each one with `generate_video` (image-to-video, 5 s, 9:16). Pick models with `models_explore`.
  4. Download each clip to `clips/<ID>.mp4`.
- **B. The user generates** (Higgsfield web, Kling, Seedance, Hailuo...): send them `prompts.md`.
  They save clips as `clips/S01.mp4`... and upload them. Clips can be any length; set `in` to choose the best 2–3 s.
- **C. No video model**: use AI or user **stills** as `type: "still"`. Camera moves, shake and whips
  make them feel animated (motion-comic look). This works today with no credits.

Real screens: put BISTRO screenshots in `ui/` (ask the user for clothing-mode screenshots, or build
them as HTML in BISTRO's layout, as in the clothing ad, and screenshot them with Playwright).

## Step 5: voices
- ElevenLabs: set `voice_id` per speaker, then run `python3 $SK/scripts/tts.py PROJECT`. The key is injected by
  the proxy (request_credential, host api.elevenlabs.io, header xi-api-key). The key can't list voices,
  so ask the user for the voice IDs, or let them generate voices themselves from a voice script
  (one line per row, with the speaker and the shot).
- The user's own recording: place each line with `{src, from, to}` cuts (find the gaps with
  `ffmpeg -af silencedetect=n=-35dB:d=0.3`).

## Step 6: music + assemble
```bash
python3 $SK/scripts/music.py PROJECT/music.wav --sec 45 --mood fun   # or a licensed track
python3 $SK/scripts/assemble.py PROJECT --scale 0.5 --sheet           # fast preview + contact sheet
python3 $SK/scripts/assemble.py PROJECT --sheet                       # final 1080x1920 -> PROJECT/out/final.mp4
python3 $SK/scripts/assemble.py PROJECT --only S03,S07                # rebuild some shots only
```
Always open `out/sheet.jpg` and a few full-res frames (captions, UI, end card) before sending.
The mix is loudness-normalised to -14 LUFS, and the music is ducked under the voices.

## Local anime keyframes (no credits, CPU)
`scripts/gen_anime.py JOBS.json OUTDIR` runs Lykon/AnyLoRA (SD 1.5 anime, CreativeML OpenRAIL-M) with
LCM-LoRA, 6 steps, about 65 s per 512×912 image on 4 CPUs, then upscales it 2.1×.
- Setup: `pip install --break-system-packages torch diffusers transformers accelerate peft safetensors`
  (about 6 GB). The models download from huggingface.co on first run.
- Characters as booru-style tags, fixed per character (e.g. "1boy, messy black hair, orange bomber
  jacket, white t-shirt"). Keep each prompt under about 60 words (CLIP's limit is 77 tokens).
- Make 2 seeds per shot, pick the takes where outfits match across shots, then animate with
  `3d:` moves. Example project: `templates/anime_example.jobs.json` (the BISTRO clothing example).
- Limits: identity drifts a little between shots (no IP-Adapter on CPU), hands can be off, and props like
  "pile of clothes" are often ignored. Frame shots so faces and outfits carry the gag.

## 3D camera engine (Higgsfield-style moves from ONE still, CPU only)
`scripts/cam3d.py` estimates depth with Depth Anything V2 small (ONNX, auto-downloaded to
`~/.cache/bistro-models`, 99 MB) and re-projects the still for a moving virtual camera. Near things
move more than far things, so it reads as a real camera, not a flat zoom. Rendering takes about 3 s per
second of 1080p video (about 15 s with `mblur` 2 at 1920×1080).
- In shots.json, on `still` / `ui` / `endcard` shots: `"move": "3d:<preset>"`, plus `amount` (0.6–1.5),
  `ease` (inout|out|in|linear|expo), `handheld` (0–5 = organic shake), `mblur` (1–3 subframes),
  and `focus_depth` (0–1; the plane that stays still on orbits).
- Presets:
  - `dolly_in`, `dolly_out`, `push`
  - `orbit_l`, `orbit_r` (locked on the subject)
  - `crane_up`, `crane_down`
  - `truck_l`, `truck_r`
  - `dolly_zoom_in`, `dolly_zoom_out` (vertigo; keep `amount` ≤ 1.2 or edges tear)
  - `fpv` (dive + roll), `handheld`, `static`
- Standalone: `python3 cam3d.py IMG OUT.mp4 --preset orbit_r --dur 3 --size 1080x1920 --depth-out d.png`.
- This is how route C (stills, no video model) looks premium: one strong still per shot plus a 3D move.
  Works best when the image has a clear foreground subject and a background.

## Pro finish (global, under the captions)
`"finish": {"look": "anime_pop", "bloom": 0.22, "vignette": true, "grain": 5, "fringe": 1, "letterbox": 0.0}`
- Looks: `anime_pop`, `warm_cinema`, `teal_orange`, `clean_bright`, `night` (also usable per shot as `"grade"`).
- Defaults that look premium: `anime_pop` + bloom 0.2 + vignette + grain 4–6. Keep `fringe` at 0–1.

## Real AI motion (characters actually moving)
True video diffusion (Kling/Seedance/Wan/LTX) needs a 24–80 GB GPU. This container has 4 CPUs and no
GPU, so it can't run them locally. Options:
1. Higgsfield MCP (route A).
2. The user generates the clips (route B).
3. A rented GPU running open weights (Wan 2.2 I2V or LTX-2 distilled). Needs a GPU host that the
   environment's network allows.

Always combine AI clips with the 3D-camera stills for inserts and wide shots.

## Analysing a new reference
`bash $SK/scripts/analyze_ref.sh REF.mp4 OUTDIR` gives cut times, the shot list skeleton, a contact
sheet, the speech gaps and loudness. Read the sheet, then write the breakdown like `reference/breakdown.md`.

## Gotchas
- Captions and the end card are rendered by Chromium (`textlayer.js`) because libass breaks Arabic
  shaping and RTL order around coloured words. Don't switch back to ASS/drawtext.
- AI clips drift off-model: always generate from start images made with the character sheets; reject clips
  with morphing hands/faces; use `in` to pick the clean 2 s.
- Text inside AI clips (signs, screens) comes out as gibberish: prompt "no text", and cover screens with `ui` shots.
- Keep each caption under about 38 characters per line on 9:16.

## Setup (fresh container)
`pip install --break-system-packages onnxruntime opencv-python-headless` (numpy, Pillow, Playwright and
ffmpeg are preinstalled). The depth model downloads itself on first use from huggingface.co.
