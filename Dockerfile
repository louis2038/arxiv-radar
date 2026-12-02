FROM docker.io/library/python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 VEILLE_DB=/data/articles.sqlite3
WORKDIR /app
COPY requirements-server.txt requirements-model.txt requirements-mcp.txt ./
RUN pip install --no-cache-dir -r requirements-server.txt \
    && groupadd --system --gid 10001 veille \
    && useradd --system --uid 10001 --gid 10001 --no-create-home veille \
    && install -d -o 10001 -g 10001 /data
COPY veille_asgi.py veille_mcp.py veille_server.py server_store.py axis_evaluations.py article_store.py catalog_import.py \
     domain_scoring.py research_profiles.py scite_metrics.py migrate_legacy.py ./
COPY web/ ./web/
USER 10001:10001
EXPOSE 8765/tcp
CMD ["uvicorn", "veille_asgi:create_asgi_app", "--factory", "--host", "0.0.0.0", "--port", "8765", "--workers", "1", "--lifespan", "on", "--ws", "none"]
