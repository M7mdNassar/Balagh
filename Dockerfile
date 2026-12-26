FROM node:24-bookworm-slim AS web-build
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/index.html frontend/mini.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
ENV VITE_API_BASE_URL=/api/v1
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.13.7 AS uv

FROM python:3.12-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY backend/src ./src
RUN uv sync --locked --no-dev --no-editable
COPY --from=web-build /build/dist /app/web
ENV PATH="/app/backend/.venv/bin:$PATH" WEB_DIST_DIR=/app/web PYTHONUNBUFFERED=1
USER 65532:65532
CMD ["sh", "-c", "exec uvicorn balagh.main:app --host 0.0.0.0 --port \"${PORT:-10000}\" --no-access-log"]
