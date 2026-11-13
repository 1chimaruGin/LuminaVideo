# `cpu-render` pool: ffmpeg composition + Chromium caption rasterization.
#
# This is the expensive image and the expensive pool — it is why the render workers run on
# dedicated hardware rather than a hyperscaler. Keep it separate from the API image so the
# API never pays for a 400MB browser it does not use.
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg \
      fonts-noto-core fonts-noto-cjk fonts-noto-unhinted \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY services/lumina/pyproject.toml services/lumina/uv.lock ./
RUN uv sync --frozen --no-dev --extra render --no-install-project

# Chromium only — the full Playwright browser set is three browsers we never use.
RUN uv run playwright install --with-deps chromium

COPY services/lumina/src ./src
# The Lumina mark every beta export carries (`compose.ffmpeg.own_logo`, `MARK_FILE`). It was
# still the old disc here after the mark changed, and with no `lumina-mark.png` in the image
# every production export went out with no mark at all. `test_images` holds the two together.
COPY logo/lumina-mark.png ./logo/
# Stickers (`compose.stickers`): compose lays them over the video, so the files must be here.
COPY stickers ./stickers
# Caption faces: Chromium draws captions and the editor previews them from /fonts, so both
# images need them. `var/` is not in git; fetched here, and the build fails if one is missing.
COPY services/lumina/scripts/fetch_fonts.py ./scripts/
RUN uv sync --frozen --no-dev --extra render
RUN .venv/bin/python scripts/fetch_fonts.py

ENV PATH="/app/.venv/bin:$PATH"
CMD ["python", "-m", "lumina.workers.render"]
