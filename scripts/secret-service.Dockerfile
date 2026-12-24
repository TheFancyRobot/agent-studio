FROM python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e AS base
WORKDIR /studio
RUN pip install --no-cache-dir uv==0.14.0
COPY pyproject.toml uv.lock README.md LICENSE THIRD_PARTY.md ./
COPY src/agent_studio/*.py src/agent_studio/*.yaml src/agent_studio/wyoming-requirements.txt src/agent_studio/
RUN uv sync --locked --no-dev --no-editable --no-cache
ENV PATH="/studio/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
CMD ["timeout", "60", "python", "/studio/secret_service.py"]

FROM base AS kwallet
RUN apt-get update && apt-get install -y --no-install-recommends dbus-daemon kwallet6 libqca-qt6-plugins \
    && rm -rf /var/lib/apt/lists/*
COPY scripts/secret_service.py ./
USER nobody

FROM base AS gnome
RUN apt-get update && apt-get install -y --no-install-recommends dbus-daemon gnome-keyring \
    && rm -rf /var/lib/apt/lists/*
COPY scripts/secret_service.py ./
USER nobody
