#!/usr/bin/env bash
# Installs everything Anime Studio needs (Debian/Ubuntu or macOS with Homebrew).
set -euo pipefail
cd "$(dirname "$0")"

if command -v apt-get >/dev/null; then
  SUDO=$([ "$(id -u)" = 0 ] && echo "" || echo sudo)
  $SUDO apt-get update -q
  $SUDO apt-get install -y -q ffmpeg fonts-noto-cjk fonts-noto-core libraqm0 python3-venv
elif command -v brew >/dev/null; then
  brew install ffmpeg font-noto-sans-cjk || brew install ffmpeg
else
  echo "Install ffmpeg and a CJK font (Noto Sans CJK) manually, then re-run." >&2
fi

python3 -m venv .venv
. .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements.txt

# Pre-download the Whisper speech model used by the analyzer (~460 MB)
python - <<'EOF'
from faster_whisper import WhisperModel
WhisperModel("small", device="cpu", compute_type="int8")
print("whisper model ready")
EOF

echo
echo "Done. Start the app with:"
echo "  . .venv/bin/activate && uvicorn studio.server:app --port 8000"
echo "Voices need ELEVENLABS_API_KEY set in your environment."
