#!/usr/bin/env python3
"""Assemble an anime-style ad from a project folder that holds shots.json.

    python3 assemble.py PROJECT_DIR                 # full render -> PROJECT_DIR/out/final.mp4
    python3 assemble.py PROJECT_DIR --scale 0.5     # fast half-size preview
    python3 assemble.py PROJECT_DIR --only S03,S04  # rebuild some segments, then re-concat
    python3 assemble.py PROJECT_DIR --sheet         # also write out/sheet.jpg (1 frame per shot)

Shot types: clip (AI video), still (image animated by camera moves), ui (real screenshot
inside a monitor/phone frame), endcard (real logo + tagline + CTA).
See ../SKILL.md and ../templates/shots.example.json for every field.
"""
import argparse, json, math, os, shutil, subprocess, sys

SK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = os.path.join(SK, 'assets', 'fonts')
SFXDIR = os.path.join(SK, 'assets', 'sfx')
RLM = '\u200f'


def run(cmd, quiet=True):
    r = subprocess.run(cmd, capture_output=quiet, text=True)
    if r.returncode != 0:
        sys.stderr.write((r.stderr or '')[-3000:])
        raise SystemExit('command failed: ' + ' '.join(cmd[:6]) + ' ...')
    return r


def media_dur(p):
    out = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                   '-of', 'csv=p=0', p], text=True).strip()
    return float(out)


def ass_color(hexc, alpha=0):
    h = hexc.lstrip('#')
    r, g, b = h[0:2], h[2:4], h[4:6]
    return '&H%02X%s%s%s' % (alpha, b, g, r)


# ---------------------------------------------------------------- planning
def load(project):
    with open(os.path.join(project, 'shots.json'), encoding='utf-8') as f:
        cfg = json.load(f)
    cfg.setdefault('size', [1080, 1920])
    cfg.setdefault('fps', 24)
    cfg.setdefault('speakers', {})
    cfg.setdefault('highlight', [])
    cfg.setdefault('auto_sfx', True)
    return cfg


def voice_path(project, v):
    """A line's voice: "vo/a.mp3" or {"src": "vo/all.wav", "from": 3.2, "to": 5.9}."""
    if not v:
        return None, 0, 0
    if isinstance(v, str):
        v = {'src': v}
    p = os.path.join(project, v['src'])
    a = float(v.get('from', 0))
    b = float(v['to']) if 'to' in v else media_dur(p)
    return p, a, b - a


def plan(project, cfg):
    """Resolve every shot's real duration (stretched to fit its voices) and absolute times."""
    t0 = 0.0
    for s in cfg['shots']:
        d = float(s.get('dur', 2.5))
        for ln in s.get('lines', []):
            ln.setdefault('at', 0.15)
            p, a, L = voice_path(project, ln.get('voice'))
            ln['_voice'] = (p, a, L) if p else None
            if p:
                need = ln['at'] + L + float(s.get('tail', 0.3))
                if need > d:
                    print('  %s: stretched %.2fs -> %.2fs to fit the voice' % (s['id'], d, need))
                    d = need
                ln.setdefault('dur', L + 0.25)
            else:
                ln.setdefault('dur', max(0.8, d - ln['at'] - 0.1))
        s['_dur'] = round(d * cfg['fps']) / cfg['fps']
        s['_t0'] = t0
        t0 += s['_dur']
    cfg['_total'] = t0
    return cfg


# ---------------------------------------------------------------- PIL helpers
def pil():
    from PIL import Image, ImageDraw, ImageFilter, ImageOps
    return Image, ImageDraw, ImageFilter, ImageOps


def cover(img, W, H):
    Image = pil()[0]
    r = max(W / img.width, H / img.height)
    img = img.resize((max(W, round(img.width * r)), max(H, round(img.height * r))), Image.LANCZOS)
    x, y = (img.width - W) // 2, (img.height - H) // 2
    return img.crop((x, y, x + W, y + H))


def render_ui(project, s, W, H, out):
    """Real screenshot inside a monitor or phone, on a blurred anime background (or a gradient)."""
    Image, ImageDraw, ImageFilter, _ = pil()
    W2, H2 = W * 2, H * 2
    shot = Image.open(os.path.join(project, s['src'])).convert('RGB')
    if s.get('crop'):  # [x, y, w, h] as fractions: show only part of the screenshot (bigger UI on 9:16)
        cx, cy, cw, ch = s['crop']
        shot = shot.crop((int(cx * shot.width), int(cy * shot.height), int((cx + cw) * shot.width), int((cy + ch) * shot.height)))
    if s.get('bg'):
        bgp = os.path.join(project, s['bg'])
        if bgp.lower().endswith(('.mp4', '.mov', '.webm')):  # use a frame of an AI clip as the backdrop
            still = out + '_bg.jpg'
            run(['ffmpeg', '-v', 'error', '-y', '-ss', str(s.get('bg_at', 1.0)), '-i', bgp, '-frames:v', '1', still])
            bgp = still
        bg = cover(Image.open(bgp).convert('RGB'), W2, H2)
        bg = bg.filter(ImageFilter.GaussianBlur(W2 // 90))
        bg = Image.blend(bg, Image.new('RGB', bg.size, (20, 16, 12)), 0.25)
    else:
        bg = Image.new('RGB', (W2, H2), (238, 230, 220))
        g = ImageDraw.Draw(bg)
        for y in range(H2):
            k = y / H2
            g.line([(0, y), (W2, y)], fill=(int(246 - 30 * k), int(238 - 34 * k), int(228 - 36 * k)))
    dev = s.get('device', 'monitor')
    if dev == 'phone':
        sw = int(min(W2 * 0.62, H2 * 0.36))
        sh = int(sw * shot.height / shot.width) if shot.height > shot.width else int(sw * 2.05)
        bz, rad = sw // 22, sw // 7
    elif dev == 'none':
        sw = int(W2 * 0.9)
        sh = int(sw * shot.height / shot.width)
        bz, rad = 0, W2 // 60
    else:  # monitor
        sw = int(min(W2 * 0.9, H2 * 0.9 * 16 / 10))
        sh = int(sw * shot.height / shot.width)
        bz, rad = sw // 40, sw // 60
    scr = cover(shot, sw, sh)
    bw, bh = sw + 2 * bz, sh + 2 * bz
    x0, y0 = (W2 - bw) // 2, int((H2 - bh) * float(s.get('y', 0.45)))
    sh_l = Image.new('L', (W2, H2), 0)
    ImageDraw.Draw(sh_l).rounded_rectangle([x0 + bz, y0 + bz * 2, x0 + bw + bz, y0 + bh + bz * 3], rad + bz, fill=150)
    bg.paste((0, 0, 0), (0, 0), sh_l.filter(ImageFilter.GaussianBlur(W2 // 40)))
    d = ImageDraw.Draw(bg)
    if dev == 'monitor':
        cx = W2 // 2
        d.rectangle([cx - bw // 14, y0 + bh - 4, cx + bw // 14, y0 + bh + bh // 7], fill=(40, 40, 44))
        d.rounded_rectangle([cx - bw // 5, y0 + bh + bh // 7, cx + bw // 5, y0 + bh + bh // 7 + bz * 2], bz, fill=(30, 30, 34))
    if bz:
        d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], rad + bz, fill=(22, 22, 26))
    m = Image.new('L', (sw, sh), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, sw - 1, sh - 1], rad, fill=255)
    bg.paste(scr, (x0 + bz, y0 + bz), m)
    bg.save(out, quality=95)


# ---------------------------------------------------------------- looks + finishing (applied with ffmpeg)
LOOKS = {
    'anime_pop':   "eq=saturation=1.18:contrast=1.07:brightness=0.01,curves=all='0/0 0.25/0.22 0.75/0.8 1/1'",
    'warm_cinema': "colorbalance=rs=0.04:gs=0.01:bs=-0.05:rh=0.03:bh=-0.04,eq=saturation=1.08:contrast=1.05,curves=all='0/0.02 0.5/0.5 1/0.97'",
    'teal_orange': "colorbalance=rs=-0.06:gs=-0.01:bs=0.07:rh=0.07:gh=0.01:bh=-0.06,eq=saturation=1.12:contrast=1.08",
    'clean_bright': "eq=saturation=1.05:contrast=1.03:brightness=0.03:gamma=1.03",
    'night':       "colorbalance=rs=-0.05:bs=0.08:rm=-0.03:bm=0.05,eq=brightness=-0.04:saturation=0.9:contrast=1.1",
    'none': 'null',
}


def finish_chain(cfg, W, H):
    """Global pro finish: look, bloom, chromatic fringe, vignette, grain, letterbox."""
    fx = cfg.get('finish', {})
    if not fx:
        return 'null'
    parts = []
    if fx.get('look'):
        parts.append(LOOKS.get(fx['look'], fx['look']))
    if fx.get('bloom'):
        b = float(fx['bloom'])
        parts.append("split[fa][fb];[fb]curves=all='0/0 0.62/0 1/1',gblur=sigma=%d[fg];"
                     "[fa][fg]blend=all_mode=screen:all_opacity=%.2f" % (max(8, W // 60), b))
    if fx.get('fringe'):
        k = int(fx['fringe'])
        parts.append('rgbashift=rh=-%d:bh=%d' % (k, k))
    if fx.get('vignette'):
        parts.append('vignette=angle=%.3f' % (math.pi / float(fx.get('vignette_div', 5))))
    if fx.get('grain'):
        parts.append('noise=alls=%d:allf=t' % int(fx['grain']))
    if fx.get('letterbox'):
        bh = int(H * float(fx['letterbox']))
        parts.append('drawbox=x=0:y=0:w=iw:h=%d:color=black:t=fill,drawbox=x=0:y=ih-%d:w=iw:h=%d:color=black:t=fill' % (bh, bh, bh))
    return ','.join(parts) if parts else 'null'


# ---------------------------------------------------------------- video segments
def move_exprs(s, W, H, fps, D):
    """zoompan expressions for camera moves. The input is pre-scaled to 2W x 2H."""
    N = max(1, round(D * fps))
    mv = s.get('move', 'push')
    amt = float(s.get('amount', 0.08))
    base = 1.0
    if s.get('shake'):
        base = 1.0 + float(s.get('shake')) * 2.2
    p = 'min(on/%d,1)' % N
    ease = '(1-pow(1-%s,2))' % p
    z = {'none': '1',
         'push': '(1+%f*%s)' % (amt, ease),
         'pull': '(1+%f*(1-%s))' % (amt, ease),
         'crash': '(1+%f*min(on/%d,1))' % (amt * 3, max(2, round(0.25 * fps))),
         'punch': '(1+%f*max(0,1-on/%d))' % (amt * 2.5, max(2, round(0.2 * fps))),
         'pan_l': '1.12', 'pan_r': '1.12', 'tilt_up': '1.12', 'tilt_down': '1.12'}.get(mv, '1')
    z = '(%s)*%f' % (z, base)
    fx, fy = float(s.get('focus', [0.5, 0.5])[0]), float(s.get('focus', [0.5, 0.5])[1])
    x = '(iw-iw/zoom)*%f' % fx
    y = '(ih-ih/zoom)*%f' % fy
    if mv == 'pan_l':
        x = '(iw-iw/zoom)*(1-%s)' % p
    if mv == 'pan_r':
        x = '(iw-iw/zoom)*%s' % p
    if mv == 'tilt_up':
        y = '(ih-ih/zoom)*(1-%s)' % p
    if mv == 'tilt_down':
        y = '(ih-ih/zoom)*%s' % p
    if s.get('shake'):
        a = float(s.get('shake'))
        x += '+iw*%f*(sin(on*2.7)+0.6*sin(on*5.3))' % (a * 0.5)
        y += '+ih*%f*(cos(on*3.1)+0.5*sin(on*6.1))' % (a * 0.35)
    if s.get('transition') == 'whip':
        x += '-iw*0.18*pow(max(0,1-on/%d),2)' % max(2, round(0.12 * fps))
    x = 'max(0,min(iw-iw/zoom,%s))' % x
    y = 'max(0,min(ih-ih/zoom,%s))' % y
    return z, x, y


def build_segment(project, cfg, s, W, H, fps, segdir):
    D = s['_dur']
    out = os.path.join(segdir, s['id'] + '.mp4')
    typ = s.get('type', 'clip')
    W2, H2 = W * 2, H * 2
    pre = []
    if typ == 'clip':
        src = os.path.join(project, s['src'])
        speed = float(s.get('speed', 1.0))
        inp = ['-ss', str(s.get('in', 0)), '-t', '%.3f' % (D * speed + 0.5), '-i', src]
        pre = ['setpts=(PTS-STARTPTS)/%f' % speed]
        if s.get('reverse'):
            pre.append('reverse')
    else:
        if typ == 'ui':
            img = os.path.join(segdir, s['id'] + '_ui.jpg')
            render_ui(project, s, W, H, img)
        elif typ == 'endcard':
            img = os.path.join(segdir, s['id'] + '_card.jpg')
            render_endcard(project, cfg, s, W, H, img, segdir)
        else:
            img = os.path.join(project, s['src'])
        inp = ['-loop', '1', '-framerate', str(fps), '-t', '%.3f' % (D + 0.2), '-i', img]
        if str(s.get('move', '')).startswith('3d:'):
            # real parallax camera move from depth (cam3d.py), then treat the result as a clip
            sys.path.insert(0, os.path.join(SK, 'scripts'))
            import cam3d
            tmp = os.path.join(segdir, s['id'] + '_3d.mp4')
            cam3d.render(img, tmp, W, H, fps, D + 0.1, s['move'][3:], float(s.get('amount', 1.0)),
                         s.get('focus_depth'), s.get('ease', 'inout'), float(s.get('handheld', 0)),
                         int(s.get('mblur', 2)))
            inp = ['-i', tmp]
            s = dict(s, move='none', shake=s.get('shake', 0))
    if typ == 'clip' and str(s.get('move', '')).startswith('3d:'):
        raise SystemExit('%s: 3d moves need a still, ui or endcard shot (use a frame as a still)' % s['id'])
    z, x, y = move_exprs(s, W, H, fps, D)
    vf = pre + [
        'fps=%d' % fps,
        'scale=%d:%d:force_original_aspect_ratio=increase:flags=lanczos' % (W2, H2),
        'crop=%d:%d' % (W2, H2),
        'tpad=stop_mode=clone:stop_duration=%.3f' % D,
        'trim=duration=%.4f' % D, 'setpts=PTS-STARTPTS',
        "zoompan=z='%s':x='%s':y='%s':d=1:s=%dx%d:fps=%d" % (z, x, y, W, H, fps),
        'setsar=1',
    ]
    if s.get('grade'):
        vf.append(LOOKS.get(s['grade'], s['grade']))  # a look name or a raw ffmpeg filter
    tr = s.get('transition', 'cut')
    if tr == 'whip':
        vf.append("avgblur=sizeX=%d:sizeY=1:enable='lt(t,0.1)'" % max(8, W // 30))
    elif tr == 'flash':
        vf.append('fade=t=in:st=0:d=0.14:color=white')
    elif tr == 'fade':
        vf.append('fade=t=in:st=0:d=0.3')
    if s.get('out') == 'fade':
        vf.append('fade=t=out:st=%.3f:d=0.35' % (D - 0.35))
    vf.append('format=yuv420p')
    run(['ffmpeg', '-v', 'error', '-y'] + inp + ['-vf', ','.join(vf), '-frames:v', str(round(D * fps)),
         '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-r', str(fps), out])
    return out


# ---------------------------------------------------------------- text layers (Chromium: correct Arabic shaping + RTL)
def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def hl_html(text, words, color):
    out = esc(text)
    for w in sorted(words, key=len, reverse=True):
        out = out.replace(esc(w), '<span style="color:%s;white-space:nowrap">%s</span>' % (color, esc(w)))
    return out.replace('\n', '<br>')


def textlayer(job, segdir, name):
    jp = os.path.join(segdir, name + '.json')
    json.dump(job, open(jp, 'w', encoding='utf-8'), ensure_ascii=False)
    run(['node', os.path.join(SK, 'scripts', 'textlayer.js'), jp])


def build_captions(cfg, segdir):
    """One transparent PNG per spoken line: speaker label chip + line box, brand words highlighted."""
    W, H = cfg['size']
    st = cfg.get('subtitle', {})
    fs = int(st.get('size', round(min(W, H) * 0.054)))
    hi = st.get('highlight_color', '#ffd23f')
    items, caps = [], []
    for s in cfg['shots']:
        for i, ln in enumerate(s.get('lines', [])):
            if not ln.get('text') or ln.get('show') is False:
                continue
            sp = cfg['speakers'].get(ln.get('who', ''), {})
            label = ln.get('label', sp.get('label', ''))
            out = os.path.join(segdir, 'cap_%s_%d.png' % (s['id'], i))
            lab = ('<div style="background:rgba(0,0,0,.5);color:%s;font-weight:700;font-size:%dpx;'
                   'padding:%dpx %dpx %dpx;border-radius:%dpx">%s</div>' % (
                       sp.get('color', '#3de0c8'), int(fs * .6), fs // 7, fs // 3, fs // 10, fs // 5, esc(label))) if label else ''
            html = ('<div id="c" style="position:absolute;left:50%%;bottom:0;transform:translateX(-50%%);'
                    'display:flex;flex-direction:column;align-items:center;gap:%dpx;direction:rtl;padding:%dpx;'
                    'width:max-content;max-width:%dpx">%s<div style="background:rgba(0,0,0,.58);color:#fff;'
                    'font-weight:800;font-size:%dpx;line-height:1.38;padding:%dpx %dpx %dpx;border-radius:%dpx;'
                    'text-align:center;text-shadow:0 2px 8px rgba(0,0,0,.45)">%s</div></div>') % (
                        fs // 8, fs // 6, int(W * .88), lab, fs, fs // 6, fs // 2.4, fs // 10, fs // 4,
                        hl_html(ln['text'], cfg['highlight'], hi))
            items.append({'out': out, 'html': html})
            a = s['_t0'] + ln['at']
            caps.append((out, a, a + ln['dur']))
    if items:
        textlayer({'W': W, 'H': H, 'fonts': FONTS, 'items': items}, segdir, 'captions')
    return caps


def render_endcard(project, cfg, s, W, H, out, segdir):
    """End card: background + the ORIGINAL logo file (tinted with a CSS mask, never redrawn) + tagline/CTA."""
    W2, H2 = W * 2, H * 2
    k = 2 * min(W, H) / 1080
    logo = s.get('logo') or os.path.join(SK, 'assets', 'bistro-wordmark.png')
    if not os.path.isabs(logo):
        logo = os.path.join(project, logo) if os.path.exists(os.path.join(project, logo)) else os.path.join(SK, logo)
    from PIL import Image
    lw0, lh0 = Image.open(logo).size
    lw = int(W2 * float(s.get('logo_w', 0.62)))
    lh = int(lw * lh0 / lw0)
    acc = cfg.get('accent', '#ff6b3d')
    bg = ''
    if s.get('bg'):
        bg = ('<div style="position:absolute;inset:-40px;background:url(\'file://%s\') center/cover;filter:blur(%dpx)"></div>'
              '<div style="position:absolute;inset:0;background:rgba(250,246,240,%s)"></div>') % (
                  os.path.join(project, s['bg']), int(s.get('blur', 18) * k), s.get('dim', 0.6))
    body = bg + ('<div style="position:absolute;left:%dpx;top:%dpx;width:%dpx;height:%dpx;background:%s;'
                 '-webkit-mask:url(\'file://%s\') center/contain no-repeat"></div>') % (
                     (W2 - lw) // 2, int(H2 * s.get('logo_y', 0.36) - lh / 2), lw, lh, s.get('logo_color', '#111'), logo)
    col = 'position:absolute;left:0;right:0;text-align:center;direction:rtl;'
    if s.get('tagline'):
        body += '<div style="%stop:%dpx;font-weight:800;font-size:%dpx;line-height:1.35;color:#111;padding:0 6%%">%s</div>' % (
            col, int(H2 * s.get('tagline_y', 0.5)), int(74 * k), hl_html(s['tagline'], cfg['highlight'], acc))
    if s.get('sub'):
        body += '<div style="%stop:%dpx;font-weight:500;font-size:%dpx;color:#555">%s</div>' % (
            col, int(H2 * s.get('sub_y', 0.6)), int(42 * k), esc(s['sub']))
    if s.get('cta'):
        body += ('<div style="%stop:%dpx"><span style="display:inline-block;background:%s;color:#fff;font-weight:800;'
                 'font-size:%dpx;padding:%dpx %dpx;border-radius:999px;box-shadow:0 %dpx %dpx rgba(0,0,0,.18)">%s</span></div>') % (
            col, int(H2 * s.get('cta_y', 0.68)), acc, int(50 * k), int(22 * k), int(56 * k), int(10 * k), int(30 * k), esc(s['cta']))
    if s.get('url'):
        body += '<div style="%stop:%dpx;font-weight:700;font-size:%dpx;color:#444;direction:ltr">%s</div>' % (
            col, int(H2 * s.get('url_y', 0.79)), int(40 * k), esc(s['url']))
    html = '<div style="position:absolute;inset:0;background:%s">%s</div>' % (s.get('bg_color', '#faf6f0'), body)
    textlayer({'W': W2, 'H': H2, 'fonts': FONTS, 'items': [{'out': out, 'html': html, 'full': True}]}, segdir, s['id'] + '_card')


# ---------------------------------------------------------------- audio
AUTO_SFX = {'whip': ('whoosh.wav', -8), 'flash': ('impact.wav', -6), 'crash': ('zoom.wav', -8),
            'punch': ('hit.wav', -6)}


def ensure_sfx():
    if not os.path.exists(os.path.join(SFXDIR, 'whoosh.wav')):
        run([sys.executable, os.path.join(SK, 'scripts', 'sfx.py')])


def build_audio(project, cfg, out):
    T = cfg['_total']
    ins, chains, vo_labels, fx_labels = [], [], [], []
    k = 0
    for s in cfg['shots']:
        for ln in s.get('lines', []):
            if not ln.get('_voice'):
                continue
            p, a, L = ln['_voice']
            ins += ['-i', p]
            ms = int(1000 * (s['_t0'] + ln['at']))
            g = float(ln.get('gain', 0))
            chains.append('[%d:a]atrim=%f:%f,asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,'
                          'volume=%fdB,adelay=%d|%d[v%d]' % (k, a, a + L, g, ms, ms, k))
            vo_labels.append('[v%d]' % k)
            k += 1
        sfx = list(s.get('sfx', []))
        if cfg.get('auto_sfx') and not s.get('no_auto_sfx'):
            for key in (s.get('transition'), s.get('move')):
                if key in AUTO_SFX:
                    sfx.append({'src': '@' + AUTO_SFX[key][0], 'at': 0, 'gain': AUTO_SFX[key][1]})
        for fx in sfx:
            src = fx['src']
            p = os.path.join(SFXDIR, src[1:]) if src.startswith('@') else os.path.join(project, src)
            ins += ['-i', p]
            ms = int(1000 * (s['_t0'] + float(fx.get('at', 0))))
            chains.append('[%d:a]aresample=48000,aformat=channel_layouts=stereo,volume=%fdB,adelay=%d|%d[f%d]' % (
                k, float(fx.get('gain', -6)), ms, ms, k))
            fx_labels.append('[f%d]' % k)
            k += 1
    mix = []
    if cfg.get('music'):
        ins += ['-stream_loop', '-1', '-i', os.path.join(project, cfg['music'])]
        chains.append('[%d:a]atrim=0:%f,aresample=48000,aformat=channel_layouts=stereo,volume=%fdB,'
                      'afade=t=out:st=%f:d=1.2[mus]' % (k, T, float(cfg.get('music_gain', -16)), max(0, T - 1.2)))
        k += 1
    if vo_labels:
        chains.append('%samix=inputs=%d:normalize=0:dropout_transition=0[vo]' % (''.join(vo_labels), len(vo_labels)))
        if cfg.get('music'):
            chains.append('[vo]asplit[vo1][vo2]')
            chains.append('[mus][vo2]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=350[md]')
            mix += ['[vo1]', '[md]']
        else:
            mix += ['[vo]']
    elif cfg.get('music'):
        mix += ['[mus]']
    mix += fx_labels
    if not mix:
        return None
    ins = ['-f', 'lavfi', '-t', '%.3f' % T, '-i', 'anullsrc=r=48000:cl=stereo'] + ins
    # shift every input index by one because of the silent bed at index 0
    chains = [_shift(c) for c in chains]
    chains.append('[0:a]%samix=inputs=%d:normalize=0:dropout_transition=0,atrim=0:%f,'
                  'loudnorm=I=-14:TP=-1.5:LRA=11[aout]' % (''.join(mix), len(mix) + 1, T))
    run(['ffmpeg', '-v', 'error', '-y'] + ins + ['-filter_complex', ';'.join(chains), '-map', '[aout]',
         '-ar', '48000', '-c:a', 'pcm_s16le', out])
    return out


def _shift(chain):
    import re
    return re.sub(r'^\[(\d+):a\]', lambda m: '[%d:a]' % (int(m.group(1)) + 1), chain)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('project')
    ap.add_argument('--scale', type=float, default=1.0)
    ap.add_argument('--only', default='')
    ap.add_argument('--sheet', action='store_true')
    a = ap.parse_args()
    project = os.path.abspath(a.project)
    cfg = plan(project, load(project))
    W, H = [int(round(v * a.scale / 2) * 2) for v in cfg['size']]
    cfg['size'] = [W, H]
    fps = int(cfg['fps'])
    outdir = os.path.join(project, 'out')
    segdir = os.path.join(outdir, 'seg_%dx%d' % (W, H))
    os.makedirs(segdir, exist_ok=True)
    only = set(x for x in a.only.split(',') if x)
    ensure_sfx()
    print('timeline %.2fs, %d shots, %dx%d@%d' % (cfg['_total'], len(cfg['shots']), W, H, fps))
    segs = []
    for s in cfg['shots']:
        seg = os.path.join(segdir, s['id'] + '.mp4')
        if not only or s['id'] in only or not os.path.exists(seg):
            print('  %-5s %-7s %5.2fs @ %6.2fs' % (s['id'], s.get('type', 'clip'), s['_dur'], s['_t0']))
            build_segment(project, cfg, s, W, H, fps, segdir)
        segs.append(seg)
    lst = os.path.join(segdir, 'list.txt')
    with open(lst, 'w') as f:
        f.write(''.join("file '%s'\n" % p for p in segs))
    silent = os.path.join(outdir, 'video_nosub.mp4')
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', lst, '-c', 'copy', silent])
    caps = build_captions(cfg, segdir)
    wav = build_audio(project, cfg, os.path.join(outdir, 'mix.wav'))
    final = os.path.join(outdir, 'final.mp4' if a.scale == 1 else 'preview.mp4')
    from PIL import Image
    mv = int(cfg.get('subtitle', {}).get('margin_v', round(H * (0.12 if H > W else 0.05))))
    cmd = ['ffmpeg', '-v', 'error', '-y', '-i', silent]
    if wav:
        cmd += ['-i', wav]
    chain, last = ['[0:v]%s[fin]' % finish_chain(cfg, W, H)], 'fin'
    for j, (png, t1, t2) in enumerate(caps):
        d = t2 - t1
        cmd += ['-loop', '1', '-framerate', str(fps), '-t', '%.3f' % d, '-i', png]
        ii = j + (2 if wav else 1)
        h = Image.open(png).height
        chain.append('[%d:v]format=rgba,fade=t=in:st=0:d=0.12:alpha=1,fade=t=out:st=%.3f:d=0.1:alpha=1,'
                     'setpts=PTS-STARTPTS+%.3f/TB[c%d]' % (ii, max(0, d - 0.1), t1, j))
        chain.append("[%s][c%d]overlay=x=(W-w)/2:y='%d+%d*max(0,1-(t-%.3f)/0.14)':enable='between(t,%.3f,%.3f)':"
                     "eof_action=pass[o%d]" % (last, j, H - mv - h, max(6, H // 90), t1, t1, t2, j))
        last = 'o%d' % j
    chain.append('[%s]format=yuv420p[vout]' % last)
    cmd += ['-filter_complex', ';'.join(chain), '-map', '[vout]']
    if wav:
        cmd += ['-map', '1:a']
    cmd += ['-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-r', str(fps)]
    cmd += (['-c:a', 'aac', '-b:a', '192k', '-shortest'] if wav else ['-an'])
    cmd += ['-movflags', '+faststart', final]
    run(cmd)
    print('->', final, '%.2fs' % media_dur(final))
    if a.sheet:
        sheet = os.path.join(outdir, 'sheet.jpg')
        mids = [s['_t0'] + s['_dur'] * 0.6 for s in cfg['shots']]
        tmp = os.path.join(outdir, 'sheet_tmp')
        os.makedirs(tmp, exist_ok=True)
        for i, t in enumerate(mids):
            run(['ffmpeg', '-v', 'error', '-y', '-ss', '%.2f' % t, '-i', final, '-frames:v', '1',
                 '-vf', 'scale=%d:-2' % (360 if H > W else 480), os.path.join(tmp, '%03d.jpg' % i)])
        cols = 6 if H > W else 4
        rows = math.ceil(len(mids) / cols)
        run(['ffmpeg', '-v', 'error', '-y', '-i', os.path.join(tmp, '%03d.jpg'), '-vf',
             'tile=%dx%d:padding=6:color=white' % (cols, rows), '-frames:v', '1', sheet])
        shutil.rmtree(tmp)
        print('->', sheet)


if __name__ == '__main__':
    main()
