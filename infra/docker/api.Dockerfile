# API + `light` worker pool. No ffmpeg, no Chromium — this image stays small because it
# only ever waits on other people's APIs.
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
COPY services/lumina/pyproject.toml services/lumina/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY services/lumina/src ./src
# The `migrate` service runs `alembic upgrade head` from /app; without the ini it has no config.
COPY services/lumina/alembic.ini ./
# The Lumina mark every beta export carries (`compose.ffmpeg.own_logo`).
COPY logo/lumina-disc-1024.png ./logo/
# Caption faces: Chromium draws captions and the editor previews them from /fonts, so both
# images need them. `var/` is not in git; fetched here, and the build fails if one is missing.
COPY services/lumina/scripts/fetch_fonts.py ./scripts/
RUN uv sync --frozen --no-dev
RUN .venv/bin/python scripts/fetch_fonts.py

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "lumina.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
