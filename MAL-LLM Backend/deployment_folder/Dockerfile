# Wir nutzen ein schlankes Python Image
FROM python:3.10-slim

# Arbeitsverzeichnis im Container setzen
WORKDIR /app

# System-Abhängigkeiten installieren
# libgomp1 ist oft nötig für FAISS und Torch
RUN apt-get update && apt-get install -y \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Requirements kopieren und installieren
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Den lokal generierten Index in den Container kopieren
# WICHTIG: Der Ordner 'faiss_index' muss lokal existieren (siehe Schritt 4)
COPY faiss_index /app/faiss_index

# Den MAL-Compiler kopieren und ausführbar machen
COPY malc /app/malc
RUN chmod +x /app/malc

# Den App-Code kopieren
COPY main.py .

# Pre-download the embedding model at build time so it's baked into the image.
# This avoids HuggingFace rate-limit (429) errors on cold starts.
ENV SENTENCE_TRANSFORMERS_HOME=/app/model_cache
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-mpnet-base-v2')"

# Port freigeben (Cloud Run erwartet standardmäßig 8080)
ENV PORT=8080

# Startbefehl
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]