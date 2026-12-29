# Ubuntu 24.04 ships Python 3.12 and the PostgreSQL 16 client tools, which match the sandbox server.
FROM ubuntu:24.04 AS base
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates python3 postgresql-client-16 && rm -rf /var/lib/apt/lists/*

FROM base AS build
COPY --from=astral/uv:0.8 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/bin/python3
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY provenquery ./provenquery
RUN uv sync --frozen --no-dev --no-editable

FROM base
RUN useradd --uid 10001 --no-create-home provenquery
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 HOME=/tmp
USER provenquery
WORKDIR /tmp
EXPOSE 8000
CMD ["provenquery", "api", "--host", "0.0.0.0"]
