FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS deps

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm

# Inter stands in for Avenir Next, which only exists on macOS
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-inter \
    && rm -rf /var/lib/apt/lists/*

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TSUMEGOLAB_DATA=/data \
    TSUMEGOLAB_FONT_HEAVY=/usr/share/fonts/opentype/inter/Inter-Black.otf \
    TSUMEGOLAB_FONT_BOLD=/usr/share/fonts/opentype/inter/Inter-Bold.otf \
    TSUMEGOLAB_FONT_REGULAR=/usr/share/fonts/opentype/inter/Inter-Medium.otf

COPY --from=deps /opt/venv /opt/venv
RUN useradd --system --create-home --uid 1000 app && mkdir /data && chown app /data
USER app
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz', timeout=3)"

CMD ["tsumegolab", "serve", "--host", "0.0.0.0", "--port", "8000"]
