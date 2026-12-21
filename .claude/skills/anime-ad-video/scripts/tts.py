#!/usr/bin/env python3
"""Voice every line that has no "voice" yet with ElevenLabs, then write the paths back into shots.json.

    python3 tts.py PROJECT_DIR [--only S03] [--force] [--model eleven_multilingual_v2]

Each speaker in shots.json needs "voice_id". The API key is never read or printed here:
in a cloud session the network proxy injects it (saved with request_credential for
api.elevenlabs.io, header xi-api-key). Locally, export ELEVEN_API_KEY.
Lines with "tts": false are skipped (use that for lines the user records)."""
import argparse, json, os, shutil, ssl, sys, urllib.request

API = 'https://api.elevenlabs.io/v1/text-to-speech/%s?output_format=mp3_44100_128'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('project')
    ap.add_argument('--only', default='')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--model', default=None)
    a = ap.parse_args()
    pj = os.path.join(a.project, 'shots.json')
    cfg = json.load(open(pj, encoding='utf-8'))
    only = set(x for x in a.only.split(',') if x)
    key = os.environ.get('ELEVEN_API_KEY', 'proxy-injected')
    ctx = ssl.create_default_context(cafile='/root/.ccr/ca-bundle.crt') if os.path.exists('/root/.ccr/ca-bundle.crt') else None
    os.makedirs(os.path.join(a.project, 'vo'), exist_ok=True)
    model = a.model or cfg.get('tts_model', 'eleven_multilingual_v2')
    n = 0
    for s in cfg['shots']:
        if only and s['id'] not in only:
            continue
        for i, ln in enumerate(s.get('lines', [])):
            if ln.get('tts') is False or not ln.get('text') or (ln.get('voice') and not a.force):
                continue
            sp = cfg['speakers'].get(ln.get('who', ''), {})
            vid = sp.get('voice_id')
            if not vid:
                print('  skip %s line %d: speaker "%s" has no voice_id' % (s['id'], i, ln.get('who')))
                continue
            text = ln.get('say', ln['text'])  # "say" = spelling tuned for pronunciation
            body = {'text': text, 'model_id': model,
                    'voice_settings': {'stability': sp.get('stability', 0.4), 'similarity_boost': 0.8,
                                       'style': sp.get('style', 0.45), 'use_speaker_boost': True}}
            if sp.get('speed'):
                body['voice_settings']['speed'] = sp['speed']
            req = urllib.request.Request(API % vid, data=json.dumps(body).encode(), method='POST',
                                         headers={'xi-api-key': key, 'Content-Type': 'application/json',
                                                  'Accept': 'audio/mpeg'})
            rel = 'vo/%s_%d.mp3' % (s['id'], i)
            try:
                with urllib.request.urlopen(req, context=ctx, timeout=120) as r, open(os.path.join(a.project, rel), 'wb') as f:
                    shutil.copyfileobj(r, f)
            except urllib.error.HTTPError as e:
                sys.exit('ElevenLabs %s on %s: %s' % (e.code, s['id'], e.read()[:300].decode('utf-8', 'replace')))
            ln['voice'] = rel
            n += 1
            print('  %s line %d -> %s' % (s['id'], i, rel))
    shutil.copy(pj, pj + '.bak')
    json.dump(cfg, open(pj, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print('%d lines voiced' % n)


if __name__ == '__main__':
    main()
