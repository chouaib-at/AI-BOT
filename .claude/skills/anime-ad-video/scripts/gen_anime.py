#!/usr/bin/env python3
"""Local anime keyframes on CPU: an SD 1.5 anime model (Lykon/AnyLoRA, CreativeML OpenRAIL-M)
+ LCM-LoRA (6 steps). About 30-60 s per 512x912 image on 4 CPU cores. No GPU, no credits.

    python3 gen_anime.py JOBS.json OUTDIR [--steps 6] [--w 512 --h 912] [--only S01,S03]

JOBS = {"style": "...", "negative": "...", "characters": {"riyad": "1boy, ..."},
        "shots": [{"id": "S01", "cast": ["riyad"], "prompt": "...", "seeds": [11, 12]}]}
Writes OUTDIR/<id>_<seed>.png (2x upscaled, sharpened), then pick the best take per shot.
Respect the model licence (no illegal/harmful content; it is fine for ads)."""
import argparse, json, os, time

MODEL = 'Lykon/AnyLoRA'
LCM = 'latent-consistency/lcm-lora-sdv1-5'
NEG = ('lowres, bad anatomy, bad hands, extra fingers, missing fingers, deformed, mutated, blurry, '
       'text, watermark, signature, logo, letters, jpeg artifacts, worst quality, low quality, '
       'multiple views, split screen, border, 3d, realistic, photo')


def load(steps):
    import torch
    from diffusers import StableDiffusionPipeline, LCMScheduler
    torch.set_num_threads(os.cpu_count() or 4)
    pipe = StableDiffusionPipeline.from_pretrained(MODEL, variant='fp16', torch_dtype=torch.float32,
                                                   safety_checker=None, requires_safety_checker=False)
    pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
    pipe.load_lora_weights(LCM, adapter_name='lcm')
    pipe.fuse_lora()
    pipe.set_progress_bar_config(disable=True)
    return pipe


def upscale(img, k=2.1):
    from PIL import Image, ImageFilter
    big = img.resize((int(img.width * k), int(img.height * k)), Image.LANCZOS)
    return big.filter(ImageFilter.UnsharpMask(radius=2, percent=70, threshold=2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('jobs'); ap.add_argument('out')
    ap.add_argument('--steps', type=int, default=6); ap.add_argument('--cfg', type=float, default=1.6)
    ap.add_argument('--w', type=int, default=512); ap.add_argument('--h', type=int, default=912)
    ap.add_argument('--only', default='')
    a = ap.parse_args()
    import torch
    jobs = json.load(open(a.jobs, encoding='utf-8'))
    os.makedirs(a.out, exist_ok=True)
    only = set(x for x in a.only.split(',') if x)
    t0 = time.time()
    pipe = load(a.steps)
    print('model loaded in %.0fs' % (time.time() - t0), flush=True)
    chars = jobs.get('characters', {})
    for s in jobs['shots']:
        if only and s['id'] not in only:
            continue
        cast = ', '.join(chars[c] for c in s.get('cast', []) if c in chars)
        prompt = ', '.join(x for x in [jobs.get('style', ''), s['prompt'], cast] if x)
        neg = s.get('negative', jobs.get('negative', NEG))
        w, h = s.get('w', a.w), s.get('h', a.h)
        for seed in s.get('seeds', [1]):
            p = os.path.join(a.out, '%s_%d.png' % (s['id'], seed))
            if os.path.exists(p):
                continue
            t = time.time()
            img = pipe(prompt, negative_prompt=neg, num_inference_steps=s.get('steps', a.steps),
                       guidance_scale=s.get('cfg', a.cfg), width=w, height=h,
                       generator=torch.Generator().manual_seed(seed)).images[0]
            upscale(img).save(p)
            print('%s seed %d  %.0fs -> %s' % (s['id'], seed, time.time() - t, p), flush=True)


if __name__ == '__main__':
    main()
