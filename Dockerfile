# Harvest Orchestrator — full HTTP stack (6 agents + gateway) in one container.
# Only the gateway port (8800) is exposed; agent ports stay inside the container.
FROM python:3.12-slim

# uv (dependency/venv manager)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
ENV UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Install dependencies first for layer caching (runtime only, no dev/test tools).
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev

# Application source
COPY . .

ENV PATH="/app/.venv/bin:$PATH" \
    HARVEST_HTTP_HOST=0.0.0.0 \
    HARVEST_WORLD_DB=/data/world.db
RUN mkdir -p /data
VOLUME ["/data"]
EXPOSE 8800

# Readiness: the gateway is accepting connections on 8800.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import socket,sys; s=socket.socket(); s.settimeout(3); sys.exit(s.connect_ex(('127.0.0.1',8800)))"

CMD ["python", "-m", "harvest_common.run_http"]
