# Reference video: second-by-second breakdown

**File:** `hf_20261220_224914_…mp4` (an AI-generated anime ad for BistroPOS)
**Specs:** 45.0 s · 848×480 · 24 fps · H.264 6.4 Mbps · AAC stereo 44.1 kHz
**Measured by `studio.analyze`:** 30 shots · 1.5 s average shot · 38.6 cuts/min · colour: 28 s red, 16 s gold, 2 s neutral · flashes at 10–13, 17, 22, 25, 36–37, 40–42 s
**Language:** Japanese voice acting (Whisper confidence 0.99), one narrator tagline at the end

## Story structure (the formula)

| Act | Time | Beat | Colour | Energy |
|---|---|---|---|---|
| 1. Threat | 0–5 s | Red storm swallows a Mediterranean city; demon mecha rises | red | rising |
| 2. Pain | 5–9 s | Shop owner panics: register glitches, receipts fly (the customer's problem) | red interior | chaos |
| 3. Call to hero | 9–14 s | Lighthouse beam → golden mecha awakens | gold | power-up |
| 4. Fight | 14–33 s | Flight, landing shockwave, beam clash, punches, villain transforms | red ↔ gold | peak |
| 5. The product | 33–37 s | Hero shows a hologram: **BistroPOS** logo → QR menu + sales chart | gold | reveal |
| 6. Victory | 37–41 s | Final golden blast wipes out the villain | gold-white | climax |
| 7. Resolution | 41–45 s | Clouds part, peaceful city at sunset + tagline | warm dusk | calm |

The ad is a metaphor: **villain = business chaos, hero = the POS system**. The product shows up in act 5 only, after you're already emotionally invested.

## Every second

| t | Picture | Camera / FX | Audio |
|---|---|---|---|
| 0 | Aerial avenue to the sea, red clouds closing in | slow push-in | quiet, rumble starts |
| 1 | Red lightning strikes the avenue | lightning flash | thunder · villain: 「この町を混乱に沈めてやる」 |
| 2 | Black demon mecha rises over the skyline from a red cloud wall | tilt / rise | villain line continues |
| 3 | Close-up of the mecha's head, red eye | push-in | |
| 4 | Same, red lightning veins flare over the armour | glow and flicker | |
| 5 | Shop owner at the counter, register screen glowing red | static, red light | |
| 6 | Receipts explode into the air | fast pan, whip | whoosh |
| 7 | Glasses tip over on the table, papers flying | low angle | glass |
| 8 | Owner clutches his head in panic | close-up | civilian: 「もうどうすればいいんだ」 |
| 9 | Lighthouse on a cape at night | wide, static | music shifts |
| 10 | Lighthouse fires a golden beam across the sea | beam sweep, **flash** | |
| 11 | Golden mecha silhouetted in a giant sunburst | slow push, bloom | hero: 「この町は俺が守る」 |
| 12 | Hero's chest core ignites | glow pulse, **flash** | power-up |
| 13 | Hero launches, golden comet | speed blur, **flash** | whoosh |
| 14 | Golden streak over the city toward the red wall | pan, tracking | |
| 15 | Beam crosses the skyline | wide | |
| 16 | Hero flies through the red clouds | diagonal, speed lines | |
| 17 | Top-down: golden comet dives at the avenue | snap zoom, **flash** | |
| 18 | Landing creates a golden shockwave ring | shockwave, shake | boom |
| 19 | Hero rises, villain in the distance | low angle | |
| 20 | Standoff on the avenue with palm trees | over-the-shoulder | villain: 「邪魔をするな」 |
| 21 | Villain fires a red beam | beam | laser |
| 22 | Beam hits a golden hexagon shield | explosion, **flash** | impact |
| 23 | Hero dashes in with a flying kick | speed lines | |
| 24 | Punch into the villain's red core | impact frame | punch · hero: 「お前の支配はここまでだ」 |
| 25 | Golden fist close-up, motion smear | smear frames, **flash** | |
| 26 | Empty storefront (breather shot) | static | |
| 27 | Villain crashed in rubble | dust | |
| 28 | Villain rises again, red eye | slow push | |
| 29 | Villain charges its core | glow | villain: 「全てを破壊してやる」 |
| 30 | Villain spreads giant mechanical wings | wide, low angle | |
| 31 | Close-up of the villain's face | push | |
| 32 | Red lightning cracks across the armour | flicker | |
| 33 | Hero in front of the restaurant, holding up a hologram | static | hero: 「完璧なシステムがある」 |
| 34 | **BistroPOS logo** on the gold hologram | logo pop | shimmer |
| 35 | Hologram is blank, about to show the UI | push | |
| 36 | QR menu and sales growth chart | UI reveal, **flash** | |
| 37 | Hero's face, green core glowing | close-up | hero: 「これで終わりだ」 |
| 38 | Hero charges, villain flies in from the right | wide | |
| 39 | Golden blast against the red beam | collision | |
| 40 | The blast overpowers the beam, white-out | **flash** | boom |
| 41 | Red clouds part, god rays over the city | tilt down | music resolves · narrator: 「ビストロポス、あなたのビジネスに新たな力」 |
| 42–45 | Peaceful coastal city at sunset | static wide | tagline, fade |

## What makes it work (and how the generator copies it)

| Technique | In the reference | Generator setting |
|---|---|---|
| Fast cutting | 1.5 s average shot | `duration` per shot |
| Two-colour fight | red villain vs. gold hero | `grade: inferno / gold` |
| Flash cuts on every hit | 12 flash seconds | `transition: flash`, `fx: flash` |
| Impact frames and shake | punches, landing | `fx: impact`, `shake` |
| Speed and focus lines | flight, dash | `fx: speedlines` |
| Lightning | villain scenes | `fx: lightning` |
| Energy glow | hero, core | `fx: aura`, `glow` |
| Shockwave ring | landing | `fx: shockwave` |
| Short punchy lines | ≤ 2 s each, Japanese | `line` + ElevenLabs voices |
| Product as the hero's weapon | hologram UI | `text` / `logo` overlay in act 5 |
| Calm ending + tagline | sunset | `grade: dusk`, `fade_out` |
