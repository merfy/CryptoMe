# Stage 1: Build React/Vite frontend
FROM node:22-alpine AS web-builder
WORKDIR /app/apps/web
COPY apps/web/package*.json ./
RUN npm ci
COPY apps/web/ ./
RUN npm run build

# Stage 2: Python 3.12 runtime + FastAPI + built frontend
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=1
WORKDIR /app

RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock README.md ./
COPY packages/ ./packages/
COPY projects/ ./projects/
COPY apps/__init__.py ./apps/__init__.py
COPY apps/api/ ./apps/api/
COPY --from=web-builder /app/apps/web/dist ./apps/web/dist

RUN uv sync --frozen --no-dev

EXPOSE 8000
CMD ["uv", "run", "uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
