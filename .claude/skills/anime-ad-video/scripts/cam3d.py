#!/usr/bin/env python3
"""3D camera moves from ONE still image (2.5D parallax), CPU only.

Depth Anything V2 (small, ONNX) estimates depth, then each frame re-projects the image
for a moving virtual camera: near things move more than far things, like a real dolly/orbit.

    python3 cam3d.py IMG OUT.mp4 --preset orbit_r --dur 3 [--size 1080x1920] [--fps 24]
                     [--amount 1.0] [--focus 0.8] [--blur 3] [--depth-out d.png]

Presets: dolly_in dolly_out orbit_l orbit_r crane_up crane_down truck_l truck_r
         dolly_zoom_in dolly_zoom_out fpv handheld push static
Use it from shots.json with "move": "3d:<preset>" on still / ui / clip-frame shots.
"""
import argparse, hashlib, math, os, subprocess, sys, urllib.request
import numpy as np
import cv2

MODEL_URL = 'https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx'
CACHE = os.path.expanduser('~/.cache/bistro-models')

# preset -> function(e) giving camera params at eased progress e in [0,1]
#   tx, ty : lateral camera shift (fraction of the short side, scaled by nearness)
#   tz     : dolly toward the scene (perspective scaling of near things)
#   zoom   : lens zoom (whole frame), rot: roll in degrees, focus-locked: focal plane stays put
def _presets(A):
    return {
        'static':        lambda e: dict(),
        'push':          lambda e: dict(tz=0.10 * A * e),
        'dolly_in':      lambda e: dict(tz=0.24 * A * e),
        'dolly_out':     lambda e: dict(tz=0.24 * A * (1 - e)),
        'orbit_l':       lambda e: dict(tx=0.07 * A * (1 - 2 * e), tz=0.05 * A * e, lock=True),
        'orbit_r':       lambda e: dict(tx=-0.07 * A * (1 - 2 * e), tz=0.05 * A * e, lock=True),
        'crane_up':      lambda e: dict(ty=0.07 * A * (1 - 2 * e), tz=0.04 * A * e, lock=True),
        'crane_down':    lambda e: dict(ty=-0.07 * A * (1 - 2 * e), tz=0.04 * A * e, lock=True),
        'truck_l':       lambda e: dict(tx=0.06 * A * (1 - 2 * e)),
        'truck_r':       lambda e: dict(tx=-0.06 * A * (1 - 2 * e)),
        'dolly_zoom_in': lambda e: dict(tz=0.30 * A * e, vertigo=True),
        'dolly_zoom_out': lambda e: dict(tz=0.30 * A * (1 - e), vertigo=True),
        'fpv':           lambda e: dict(tz=0.40 * A * e, rot=4 * A * math.sin(e * math.pi * 1.5)),
        'handheld':      lambda e: dict(),
    }


EASE = {
    'inout': lambda x: x * x * (3 - 2 * x),
    'out': lambda x: 1 - (1 - x) ** 3,
    'in': lambda x: x ** 3,
    'linear': lambda x: x,
    'expo': lambda x: 1 - 2 ** (-10 * x) if x < 1 else 1.0,
}


def get_model():
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, 'dav2s.onnx')
    if not os.path.exists(p):
        print('downloading Depth Anything V2 small (99 MB) ...', file=sys.stderr)
        urllib.request.urlretrieve(MODEL_URL, p + '.part')
        os.replace(p + '.part', p)
    return p


def estimate_depth(img_rgb):
    """Relative nearness in [0,1] (1 = closest), same size as the image. Cached by content."""
    key = hashlib.md5(img_rgb[::7, ::7].tobytes()).hexdigest()[:16]
    cp = os.path.join(CACHE, 'depth_%s_%dx%d.npy' % (key, img_rgb.shape[1], img_rgb.shape[0]))
    if os.path.exists(cp):
        return np.load(cp)
    import onnxruntime as ort
    sess = ort.InferenceSession(get_model(), providers=['CPUExecutionProvider'])
    h, w = img_rgb.shape[:2]
    s = 518 / min(h, w)
    nh, nw = max(14, int(round(h * s / 14)) * 14), max(14, int(round(w * s / 14)) * 14)
    x = cv2.resize(img_rgb, (nw, nh), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255
    x = (x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    d = sess.run(None, {'pixel_values': x})[0][0]
    d = cv2.resize(d, (w, h), interpolation=cv2.INTER_CUBIC)
    lo, hi = np.percentile(d, 1), np.percentile(d, 99.5)
    d = np.clip((d - lo) / (hi - lo + 1e-6), 0, 1).astype(np.float32)
    np.save(cp, d)
    return d


def prep_depth(d, W, H, blur=3):
    """Fatten near edges (fewer tears around the subject) and smooth."""
    k = max(3, int(min(W, H) / 120) | 1)
    d = cv2.dilate(d, np.ones((k, k), np.uint8))
    if blur:
        d = cv2.GaussianBlur(d, (0, 0), blur)
    return d


def cover(img, W, H, oversample=1.5):
    h, w = img.shape[:2]
    r = max(W / w, H / h) * oversample
    img = cv2.resize(img, (int(round(w * r)), int(round(h * r))),
                     interpolation=cv2.INTER_AREA if r < 1 else cv2.INTER_LANCZOS4)
    tw, th = int(W * oversample), int(H * oversample)
    y0, x0 = (img.shape[0] - th) // 2, (img.shape[1] - tw) // 2
    return img[y0:y0 + th, x0:x0 + tw]


class Camera:
    def __init__(self, img_rgb, W, H, focus=None, blur=3, overscan=1.06):
        self.W, self.H = W, H
        self.src = cover(img_rgb, W, H)
        self.Hs, self.Ws = self.src.shape[:2]
        self.d = prep_depth(estimate_depth(self.src), self.Ws, self.Hs, blur)
        # subject plane: the near-ish stuff in the centre of frame
        cy, cx = self.Hs // 2, self.Ws // 2
        centre = self.d[cy - self.Hs // 4:cy + self.Hs // 4, cx - self.Ws // 4:cx + self.Ws // 4]
        self.focus = float(np.percentile(centre, 70)) if focus is None else float(focus)
        self.overscan = overscan
        gx, gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
        sc = self.Ws / W
        self.px = (gx + 0.5) * sc - self.Ws / 2  # output pixel, source px units, centred
        self.py = (gy + 0.5) * sc - self.Hs / 2
        self.short = min(self.Ws, self.Hs)

    def frame(self, tx=0.0, ty=0.0, tz=0.0, zoom=1.0, rot=0.0, lock=False, vertigo=False, iters=7):
        """Inverse map with fixed-point iteration (parallax-occlusion style)."""
        f = self.focus
        Z = zoom * self.overscan
        if vertigo:  # keep the subject the same size while the background warps
            Z = Z * (1 - tz * f)
        px, py = self.px, self.py
        if rot:
            a = math.radians(rot)
            ca, sa = math.cos(a), math.sin(a)
            px, py = ca * px - sa * py, sa * px + ca * py
        Tx, Ty = tx * self.short, ty * self.short
        qx, qy = px / Z, py / Z
        cx, cy = self.Ws / 2, self.Hs / 2
        for _ in range(iters):
            d = cv2.remap(self.d, qx + cx, qy + cy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            par = d - (f if lock else 0.0)
            s = (1 - tz * d)  # forward: p = Z * (q + T*par) / (1 - tz*d)
            qx = px / Z * s - Tx * par
            qy = py / Z * s - Ty * par
        return cv2.remap(self.src, qx + cx, qy + cy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def handheld(t, amp=1.0, seed=3):
    r = np.random.default_rng(seed)
    ph = r.uniform(0, 6.28, 6)
    return dict(tx=amp * 0.004 * (math.sin(t * 1.7 + ph[0]) + 0.5 * math.sin(t * 4.3 + ph[1])),
                ty=amp * 0.003 * (math.sin(t * 1.3 + ph[2]) + 0.5 * math.sin(t * 3.7 + ph[3])),
                rot=amp * 0.35 * math.sin(t * 1.1 + ph[4]))


def render(img_path, out, W=1080, H=1920, fps=24, dur=3.0, preset='push', amount=1.0, focus=None,
           ease='inout', shake=0.0, mblur=1, blur=3, depth_out=None, start_frame=None):
    img = cv2.cvtColor(cv2.imread(img_path, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
    cam = Camera(img, W, H, focus=focus, blur=blur)
    if depth_out:
        cv2.imwrite(depth_out, (cam.d * 255).astype(np.uint8))
    P = _presets(amount)
    if preset not in P:
        raise SystemExit('unknown preset %s; choose from %s' % (preset, ', '.join(P)))
    fn, ez = P[preset], EASE[ease]
    N = max(1, round(dur * fps))
    hh = shake if shake else (1.0 if preset == 'handheld' else 0.0)
    enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                            '-s', '%dx%d' % (W, H), '-r', str(fps), '-i', '-', '-c:v', 'libx264',
                            '-preset', 'veryfast', '-crf', '16', '-pix_fmt', 'yuv420p', out],
                           stdin=subprocess.PIPE)
    for i in range(N):
        acc = None
        for k in range(mblur):  # temporal supersampling = real motion blur
            tt = (i + (k + 0.5) / mblur - 0.5) / max(1, N - 1)
            tt = min(1, max(0, tt))
            prm = dict(fn(ez(tt)))
            if hh:
                for key, v in handheld(tt * dur, hh).items():
                    prm[key] = prm.get(key, 0) + v
            fr = cam.frame(**prm).astype(np.float32)
            acc = fr if acc is None else acc + fr
        enc.stdin.write(np.clip(acc / mblur, 0, 255).astype(np.uint8).tobytes())
    enc.stdin.close()
    enc.wait()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('img'); ap.add_argument('out')
    ap.add_argument('--preset', default='push'); ap.add_argument('--dur', type=float, default=3)
    ap.add_argument('--size', default='1080x1920'); ap.add_argument('--fps', type=int, default=24)
    ap.add_argument('--amount', type=float, default=1.0); ap.add_argument('--focus', type=float)
    ap.add_argument('--ease', default='inout', choices=EASE); ap.add_argument('--shake', type=float, default=0)
    ap.add_argument('--mblur', type=int, default=1); ap.add_argument('--blur', type=float, default=3)
    ap.add_argument('--depth-out')
    a = ap.parse_args()
    W, H = map(int, a.size.split('x'))
    render(a.img, a.out, W, H, a.fps, a.dur, a.preset, a.amount, a.focus, a.ease, a.shake, a.mblur, a.blur, a.depth_out)
    print('->', a.out)


if __name__ == '__main__':
    main()
