# syntax=docker/dockerfile:1
#
# Sau Phone demo: one container, no API keys, no database server, no phone line.
#
#   docker compose up --build        then open http://localhost:8000
#
# The image holds the Python service (FastAPI), the playbook and demo data, and the web page the
# service serves itself. Demo mode replays scripted shops through the real search engine.
# Live calling (Sarvam + Vobiz) is switched off here on purpose: see README.md, "Live mode".

ARG PYTHON_VERSION=3.12

# ---- build: resolve and install the locked dependencies -----------------------------------------
FROM python:${PYTHON_VERSION}-slim AS build

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never

RUN pip install "uv>=0.9"

# The service must sit at <root>/apps/voice: settings.py finds playbooks/ and data/ relative to it.
WORKDIR /srv/sau-phone/apps/voice
COPY apps/voice/pyproject.toml apps/voice/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# ---- runtime ------------------------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/srv/sau-phone/apps/voice \
    PATH=/srv/sau-phone/apps/voice/.venv/bin:$PATH \
    APP_MODE=demo \
    LIVE_DIAL_ENABLED=false \
    DATABASE_URL=sqlite+aiosqlite:////tmp/sau_phone.db

RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin sau

WORKDIR /srv/sau-phone/apps/voice
COPY --from=build /srv/sau-phone/apps/voice/.venv ./.venv
COPY apps/voice/app ./app
COPY playbooks /srv/sau-phone/playbooks
COPY data /srv/sau-phone/data
COPY packages/contracts /srv/sau-phone/packages/contracts

USER sau
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=4s --start-period=15s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]

CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
