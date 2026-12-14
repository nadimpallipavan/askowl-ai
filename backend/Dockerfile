# Build from the repository root:  docker build -f backend/Dockerfile .
FROM python:3.12-slim

WORKDIR /srv/backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Meaning-based search models (about 150 MB), downloaded once at build time so the server never
# downloads anything while running. If the download fails, the image still builds and the app uses
# keyword search; see SEMANTIC_SEARCH in backend/app/core/config.py.
ENV MODELS_DIR=/srv/models
COPY backend/app/core/config.py backend/app/services/semantic.py /tmp/dl/app/
RUN cd /tmp/dl && mkdir -p app/core app/services && mv app/config.py app/core/ && mv app/semantic.py app/services/ \
    && touch app/__init__.py app/core/__init__.py app/services/__init__.py \
    && (python -c "from app.services import semantic; semantic.download()" || echo "model download failed: keyword search only") \
    && rm -rf /tmp/dl
# Spanish: English <-> Spanish translation models (about 225 MB, pinned versions, checked by SHA-256).
# If the download fails, the image still builds and Spanish can't be turned on.
COPY backend/app/core/config.py backend/app/services/translate.py backend/app/services/llm.py /tmp/dl/app/
RUN cd /tmp/dl && mkdir -p app/core app/services && mv app/config.py app/core/ && mv app/translate.py app/llm.py app/services/ \
    && touch app/__init__.py app/core/__init__.py app/services/__init__.py \
    && (python -c "from app.services import translate; translate.download()" || echo "translation download failed: English only") \
    && rm -rf /tmp/dl
ENV HF_HUB_OFFLINE=1

COPY backend/app ./app
COPY backend/data ./data
COPY frontend /srv/frontend

EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
