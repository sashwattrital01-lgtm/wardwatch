FROM node:24-bookworm-slim AS client
WORKDIR /build
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.11-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_CACHE=1 UV_PYTHON_DOWNLOADS=never
RUN pip install --no-cache-dir uv==0.13.7
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --python /usr/local/bin/python
COPY engine/ ./engine/
COPY data/ ./data/
COPY serve.py ./
COPY --from=client /build/dist ./web/dist
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health',timeout=5).close()"
CMD ["/app/.venv/bin/uvicorn", "serve:app", "--host", "0.0.0.0", "--port", "8000"]
