# Featherweight image — slim base, no native ML deps (ARCHITECTURE §2/§9).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

# Ship the reranker model (~4 MB), so a cold start needs no download.
ENV RERANK_CACHE_DIR=/opt/models
RUN python -c "from flashrank import Ranker; Ranker(cache_dir='/opt/models')"

# The embedding model (~34 MB), pinned by hash. Before the app code, so it stays cached.
ENV LOCAL_MODEL_DIR=/opt/models
COPY backend/utils/local_embeddings.py /tmp/
RUN python /tmp/local_embeddings.py /opt/models && rm /tmp/local_embeddings.py

COPY backend ./backend
# The app user cannot write bytecode, so without this every cold start compiles it again.
RUN python -m compileall -q backend

# Run as a non-root user.
RUN useradd --create-home --uid 1000 appuser
USER appuser

EXPOSE 8000

# Single uvicorn worker — Railway Hobby is a small container. `exec` via sh -c so
# Railway's injected $PORT is honoured while uvicorn receives SIGTERM directly
# (clean shutdown on redeploys).
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
