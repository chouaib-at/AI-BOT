#!/usr/bin/env python3
"""Make a royalty-free upbeat comedy/anime-ad bed.

    python3 music.py OUT.wav --sec 45 [--bpm 118] [--mood fun|epic|chill]

Swap in a licensed track whenever you have one ("music" in shots.json)."""
import argparse, wave
import numpy as np

SR = 48000
NOTES = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
MOODS = {
    'fun':   dict(bpm=120, prog=[('C', 'maj'), ('G', 'maj'), ('A', 'min'), ('F', 'maj')], swing=0.0),
    'epic':  dict(bpm=104, prog=[('A', 'min'), ('F', 'maj'), ('C', 'maj'), ('G', 'maj')], swing=0.0),
    'chill': dict(bpm=92,  prog=[('F', 'maj'), ('A', 'min'), ('D', 'min'), ('C', 'maj')], swing=0.12),
}


def hz(m):
    return 440 * 2 ** ((m - 69) / 12)


def tone(f, d, kind='saw', decay=6.0):
    tt = np.arange(int(SR * d)) / SR
    if kind == 'saw':
        x = sum(np.sin(2 * np.pi * f * k * tt) / k for k in range(1, 7))
    elif kind == 'sq':
        x = sum(np.sin(2 * np.pi * f * k * tt) / k for k in range(1, 9, 2))
    else:
        x = np.sin(2 * np.pi * f * tt)
    a = np.minimum(1, tt / 0.004)
    return x * a * np.exp(-tt * decay)


def add(buf, x, at):
    i = int(at * SR)
    if i >= len(buf):
        return
    n = min(len(x), len(buf) - i)
    buf[i:i + n] += x[:n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--sec', type=float, default=45)
    ap.add_argument('--bpm', type=float)
    ap.add_argument('--mood', default='fun', choices=MOODS)
    a = ap.parse_args()
    m = MOODS[a.mood]
    bpm = a.bpm or m['bpm']
    beat = 60 / bpm
    n = int(SR * (a.sec + 1))
    drums, bass, keys, lead = (np.zeros(n) for _ in range(4))
    rng = np.random.default_rng(3)
    tt = np.arange(int(SR * 0.3)) / SR
    kick = np.sin(2 * np.pi * (50 + 120 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 9)
    snare = rng.standard_normal(len(tt)) * np.exp(-tt * 22) * 0.5 + np.sin(2 * np.pi * 190 * tt) * np.exp(-tt * 25) * 0.4
    hat = rng.standard_normal(int(SR * 0.05)); hat = np.diff(hat, prepend=0) * np.exp(-np.arange(len(hat)) / SR * 90) * 0.18
    bars = int(a.sec / (4 * beat)) + 2
    for b in range(bars):
        root, q = m['prog'][b % len(m['prog'])]
        r = 48 + NOTES[root]
        chord = [r, r + (3 if q == 'min' else 4), r + 7]
        for k in range(4):
            t0 = (b * 4 + k) * beat
            add(drums, kick, t0)
            if k in (1, 3):
                add(drums, snare, t0)
            for h in range(2):
                add(drums, hat * (1.0 if h else 0.6), t0 + h * beat / 2 + (m['swing'] * beat if h else 0))
            add(bass, tone(hz(r - 12), beat * 0.9, 'sq', 5) * 0.5, t0)
            add(bass, tone(hz(r - 12 + (7 if k % 2 else 12)), beat * 0.45, 'sq', 8) * 0.35, t0 + beat / 2)
            for i, c in enumerate(chord):  # off-beat stabs
                add(keys, tone(hz(c + 12), beat * 0.4, 'saw', 9) * 0.16, t0 + beat / 2 + i * 0.004)
        if b % 2 == 1:  # little hook melody every other bar
            pat = [0, 2, 4, 7, 4, 2, 4, 0] if b % 4 == 1 else [7, 9, 7, 4, 2, 4, 2, 0]
            for i, iv in enumerate(pat):
                scale = [0, 2, 4, 5, 7, 9, 11, 12, 14]
                add(lead, tone(hz(r + 24 + iv), beat * 0.45, 'tri', 7) * 0.22, (b * 4) * beat + i * beat / 2)
    mix = drums * 0.9 + bass * 0.8 + keys + lead
    mix = np.tanh(mix * 1.3)
    mix = mix[:int(SR * a.sec)]
    f = int(SR * 1.5)
    mix[-f:] *= np.linspace(1, 0, f)
    mix /= np.max(np.abs(mix)) + 1e-9
    mix *= 0.85
    st = np.stack([mix, np.roll(mix, 240) * 0.96], 1)
    with wave.open(a.out, 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st * 32767).astype('<i2').tobytes())
    print('music ->', a.out, '%.1fs @ %d bpm (%s)' % (a.sec, bpm, a.mood))


if __name__ == '__main__':
    main()
