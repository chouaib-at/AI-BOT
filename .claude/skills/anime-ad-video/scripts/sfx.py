#!/usr/bin/env python3
"""Synthesize the stock sound effects into ../assets/sfx (no downloads, no licences).
Use one in shots.json as {"src": "@whoosh.wav", "at": 0.2, "gain": -6}."""
import os, wave
import numpy as np

SR = 48000
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets', 'sfx')
rng = np.random.default_rng(7)


def t(d):
    return np.arange(int(SR * d)) / SR


def env(n, a=0.005, r=None):
    e = np.ones(n)
    na = max(1, int(SR * a))
    e[:na] = np.linspace(0, 1, na)
    if r:
        nr = min(n, int(SR * r))
        e[-nr:] *= np.linspace(1, 0, nr) ** 2
    return e


def bandnoise(d, lo, hi):
    n = int(SR * d)
    x = rng.standard_normal(n)
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, n)


def sweep_noise(d, f0, f1, q=0.35):
    """Noise whose band centre glides f0 -> f1 (short overlapping chunks)."""
    n = int(SR * d)
    out = np.zeros(n)
    hop = 1024
    win = np.hanning(hop * 2)
    for i in range(0, n - hop * 2, hop):
        c = f0 * (f1 / f0) ** (i / n)
        seg = bandnoise(hop * 2 / SR, c * (1 - q), c * (1 + q))
        out[i:i + hop * 2] += seg * win
    return out


def save(name, x, peak=0.89):
    x = x / (np.max(np.abs(x)) + 1e-9) * peak
    s = np.stack([x, x], 1)
    with wave.open(os.path.join(OUT, name), 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((s * 32767).astype('<i2').tobytes())


def main():
    os.makedirs(OUT, exist_ok=True)
    d = 0.45; x = sweep_noise(d, 300, 3200); save('whoosh.wav', x * np.sin(np.pi * t(d) / d) ** 1.5)
    d = 0.6; x = sweep_noise(d, 4000, 500); save('whoosh_down.wav', x * np.sin(np.pi * t(d) / d) ** 1.5)
    d = 0.9; tt = t(d)
    boom = np.sin(2 * np.pi * (55 + 90 * np.exp(-tt * 18)) * tt) * np.exp(-tt * 5)
    save('impact.wav', boom + 0.5 * bandnoise(d, 80, 2500) * np.exp(-tt * 14))
    d = 0.25; tt = t(d)
    save('hit.wav', np.sin(2 * np.pi * (120 + 300 * np.exp(-tt * 40)) * tt) * np.exp(-tt * 18) + 0.4 * bandnoise(d, 1000, 6000) * np.exp(-tt * 60))
    d = 0.7; tt = t(d); x = sweep_noise(d, 600, 5000, 0.2) * np.linspace(0.2, 1, len(tt)) ** 2
    save('zoom.wav', x * env(len(tt), 0.01, 0.05))
    d = 0.16; tt = t(d); f = 500 + 900 * tt / d
    save('pop.wav', np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt * 28))
    d = 0.9; tt = t(d)
    save('ding.wav', sum(np.sin(2 * np.pi * f0 * tt) * np.exp(-tt * k) / (i + 1) for i, (f0, k) in enumerate([(1568, 4), (2349, 6), (3136, 9)])))
    d = 0.22; tt = t(d)
    save('beep.wav', np.sign(np.sin(2 * np.pi * 2400 * tt)) * 0.35 * env(len(tt), 0.003, 0.02))
    d = 1.0; tt = t(d)
    bell = sum(np.sin(2 * np.pi * f0 * tt) * np.exp(-tt * 5) for f0 in (2093, 2637))
    drawer = np.zeros_like(tt); drawer[:int(SR * 0.12)] = bandnoise(0.12, 100, 900) * 0.8
    save('cash.wav', drawer + np.roll(bell, int(SR * 0.08)))
    d = 0.7; tt = t(d); f = 300 + 250 * np.sin(2 * np.pi * 7 * tt) * np.exp(-tt * 2) + 200 * tt
    save('boing.wav', np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt * 4))
    d = 1.2; tt = t(d); sp = np.zeros_like(tt)
    for k in range(14):
        st = int(SR * rng.uniform(0, 0.9)); n = int(SR * 0.2); f0 = rng.uniform(2500, 6000)
        sp[st:st + n] += np.sin(2 * np.pi * f0 * tt[:n]) * np.exp(-tt[:n] * 25)
    save('sparkle.wav', sp)
    d = 0.5; tt = t(d)
    save('gasp.wav', bandnoise(d, 700, 4000) * np.sin(np.pi * tt / d) ** 0.7 * np.linspace(1, 0.5, len(tt)), 0.6)
    print('sfx ->', OUT, sorted(os.listdir(OUT)))


if __name__ == '__main__':
    main()
