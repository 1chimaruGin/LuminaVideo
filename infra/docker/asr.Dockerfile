# `asr` pool: listening to uploads (`lumina.workers.asr`).
#
# ffmpeg to decode an upload, and the local speech models: sherpa-onnx with Paraformer-zh, its
# punctuation model and Silero VAD, fetched and checked against their sums at build (~320 MB).
# No Chromium and no caption faces — those are the render image's. Its own image so it can run
# on a machine of its own, with only the database and the asset store in reach.
#
# Qwen3-ASR (~1 GB, peaks at 3.5 GB while it hears) is not baked in: mount it and set
# QWEN3_ASR_MODEL_DIR on a machine with the memory for it.
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg curl bzip2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY services/lumina/pyproject.toml services/lumina/uv.lock ./
RUN uv sync --frozen --no-dev --extra asr --no-install-project

COPY services/lumina/scripts/fetch_paraformer.sh ./scripts/
RUN bash scripts/fetch_paraformer.sh /models

COPY services/lumina/src ./src
RUN uv sync --frozen --no-dev --extra asr

ENV PATH="/app/.venv/bin:$PATH"
CMD ["python", "-m", "lumina.workers.asr"]
