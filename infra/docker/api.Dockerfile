# API + `light` worker pool. No Chromium — that stays in the render image.
#
# ffmpeg, though, is needed here: the API probes every upload with ffprobe and pulls the
# audio out of a video to transcribe it, both inline while the creator waits. Without it every
# video upload failed with a 500 on the first production deploy.
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg poppler-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY services/lumina/pyproject.toml services/lumina/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY services/lumina/src ./src
# The `migrate` service runs `alembic upgrade head` from /app; without the ini it has no config.
COPY services/lumina/alembic.ini ./
# The Lumina mark every beta export carries (`compose.ffmpeg.own_logo`, `MARK_FILE`). It was
# still the old disc here after the mark changed, and with no `lumina-mark.png` in the image
# every production export went out with no mark at all. `test_images` holds the two together.
COPY logo/lumina-mark.png ./logo/
# Stickers (`compose.stickers`): the API serves the catalogue and the files to the editor.
COPY stickers ./stickers
# Caption faces: Chromium draws captions and the editor previews them from /fonts, so both
# images need them. `var/` is not in git; fetched here, and the build fails if one is missing.
COPY services/lumina/scripts/fetch_fonts.py ./scripts/
RUN uv sync --frozen --no-dev
RUN .venv/bin/python scripts/fetch_fonts.py

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "lumina.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
