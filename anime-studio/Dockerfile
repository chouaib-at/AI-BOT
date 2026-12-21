FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg fonts-noto-core fonts-noto-cjk libraqm0 libfribidi0 libharfbuzz0b \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"

COPY studio ./studio
COPY templates ./templates

ENV ANIME_STUDIO_CACHE=/data/cache
VOLUME ["/app/workspace", "/data"]
EXPOSE 8000
# ELEVENLABS_API_KEY must be provided at runtime for voices / dubbing
CMD ["uvicorn", "studio.server:app", "--host", "0.0.0.0", "--port", "8000"]
