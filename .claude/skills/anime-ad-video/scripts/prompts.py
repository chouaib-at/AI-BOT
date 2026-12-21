#!/usr/bin/env python3
"""Turn shots.json into a prompt pack for the image + image-to-video generator.

    python3 prompts.py PROJECT_DIR   -> PROJECT_DIR/prompts.md and PROJECT_DIR/prompts.json

For every AI shot it writes: the keyframe (start image) prompt with the character sheets
it must use as references, the motion prompt for image-to-video, the clip length to ask
for, and the file name the clip must be saved as (clips/S03.mp4)."""
import json, os, sys

NEG = ('text, letters, watermark, logo, subtitles, extra fingers, deformed hands, '
       'blurry, low quality, 3d render, photorealistic, western cartoon')


def main():
    pd = sys.argv[1]
    cfg = json.load(open(os.path.join(pd, 'shots.json'), encoding='utf-8'))
    style = cfg.get('style', '')
    art = cfg.get('art_style', style)  # style without the location, for character sheets
    chars = cfg.get('characters', {})
    W, H = cfg.get('size', [1080, 1920])
    ar = '9:16' if H > W else ('16:9' if W > H else '1:1')
    md = ['# Prompt pack: %s' % cfg.get('title', ''), '',
          'Aspect ratio **%s**. Style for every image: %s' % (ar, style), '',
          '## 1. Character sheets (make these first, reuse them as references in every shot)', '']
    out = {'aspect': ar, 'characters': {}, 'shots': []}
    for k, c in chars.items():
        p = ('%s. Character turnaround sheet of %s: front, 3/4 and side view, full body, neutral pose, '
             'plus 3 expression heads (happy, shocked, angry). Plain light background.') % (art, c['look'])
        md += ['**%s** (`refs/%s.png`)' % (c.get('name', k), k), '', '```', p, '```', '']
        out['characters'][k] = {'file': 'refs/%s.png' % k, 'prompt': p}
    md += ['## 2. Shots', '',
           'Make the start image first (with the character sheets attached), check it, then animate it.',
           'Save each finished clip as `clips/<ID>.mp4`. Ask for 5 s clips; the edit uses about 2-3 s of each.', '']
    for s in cfg['shots']:
        if s.get('type', 'clip') != 'clip':
            md += ['### %s · %s (built locally, nothing to generate)' % (s['id'], s.get('type')), '']
            continue
        who = [w for w in s.get('cast', []) if w in chars]
        cast = '; '.join('%s = %s' % (chars[w].get('name', w), chars[w]['look']) for w in who)
        key = '%s. %s. %s%s Camera: %s.' % (style, s.get('scene', '').rstrip('. '), s.get('action', ''),
                                           (' Characters: ' + cast + '.') if cast else '', s.get('camera', 'medium shot'))
        if s.get('screen'):
            key += ' The screen shows a plain flat light-grey glow, no text.'
        mot = s.get('motion', '').rstrip('. ') + '.'
        if s.get('camera_move'):
            mot += ' Camera: %s.' % s['camera_move']
        mot += ' Keep the characters on-model, anime style, smooth motion, no text, no morphing.'
        md += ['### %s · %.1fs · %s' % (s['id'], float(s.get('dur', 2.5)), s.get('beat', '')), '',
               'References: ' + (', '.join('`refs/%s.png`' % w for w in who) or 'none'), '',
               'Start image:', '```', key, '```', 'Motion (image-to-video, 5 s):', '```', mot.strip(), '```',
               'Negative: `%s`' % NEG, '', 'Save as `%s`' % s.get('src', 'clips/%s.mp4' % s['id']), '']
        out['shots'].append({'id': s['id'], 'refs': ['refs/%s.png' % w for w in who], 'image_prompt': key,
                             'motion_prompt': mot.strip(), 'negative': NEG, 'save_as': s.get('src')})
    open(os.path.join(pd, 'prompts.md'), 'w', encoding='utf-8').write('\n'.join(md))
    json.dump(out, open(os.path.join(pd, 'prompts.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print('->', os.path.join(pd, 'prompts.md'))


if __name__ == '__main__':
    main()
