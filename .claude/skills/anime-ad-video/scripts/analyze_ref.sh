#!/usr/bin/env bash
# Break down a reference ad: cut times, shot lengths, a contact sheet, speech gaps, loudness.
#   bash analyze_ref.sh REF.mp4 OUTDIR
# Then Read OUTDIR/sheet.jpg (and OUTDIR/cuts.txt) and write the shot-by-shot breakdown.
set -euo pipefail
REF="$1"; OUT="$2"; mkdir -p "$OUT"
ffprobe -v error -show_entries format=duration:stream=codec_type,width,height,r_frame_rate -of compact "$REF" | tee "$OUT/info.txt"
DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$REF")
# hard cuts (threshold 0.2); bursts of cuts closer than 0.15 s are camera shakes / flashes, not cuts
ffmpeg -i "$REF" -an -filter:v "select='gt(scene,0.2)',showinfo" -f null - 2>&1 \
  | grep -o 'pts_time:[0-9.]*' | cut -d: -f2 > "$OUT/raw_cuts.txt" || true
python3 - "$OUT" "$DUR" <<'PY'
import sys
out, dur = sys.argv[1], float(sys.argv[2])
raw = [float(x) for x in open(out + '/raw_cuts.txt') if x.strip()]
cuts, burst = [0.0], []
for t in raw:
    if t - cuts[-1] < 0.35:
        burst.append(t); continue
    cuts.append(t)
cuts.append(dur)
with open(out + '/cuts.txt', 'w') as f:
    for i in range(len(cuts) - 1):
        f.write('S%02d %6.2f -> %6.2f  (%.2fs)\n' % (i + 1, cuts[i], cuts[i + 1], cuts[i + 1] - cuts[i]))
    f.write('\nshots: %d   mean %.2fs   shake/flash bursts at: %s\n' % (
        len(cuts) - 1, dur / (len(cuts) - 1), ', '.join('%.2f' % b for b in burst) or '-'))
print(open(out + '/cuts.txt').read())
PY
# contact sheet: 1 frame per second with timestamps
ffmpeg -v error -y -i "$REF" -vf "fps=1,scale=320:-2,drawtext=text='%{pts\:hms}':x=5:y=5:fontcolor=yellow:fontsize=18:box=1:boxcolor=black" "$OUT/s%03d.jpg"
N=$(ls "$OUT"/s*.jpg | wc -l); ROWS=$(( (N + 4) / 5 ))
ffmpeg -v error -y -i "$OUT/s%03d.jpg" -vf "tile=5x${ROWS}" -frames:v 1 "$OUT/sheet.jpg"
rm -f "$OUT"/s[0-9]*.jpg
# speech / silence map and loudness
ffmpeg -i "$REF" -vn -af silencedetect=n=-35dB:d=0.3 -f null - 2>&1 | grep -o 'silence_[a-z]*: [0-9.]*' > "$OUT/silence.txt" || true
ffmpeg -i "$REF" -vn -af ebur128 -f null - 2>&1 | grep -E '^\s+(I|LRA):' | head -2 | tee "$OUT/loudness.txt" || true
echo "sheet -> $OUT/sheet.jpg"
