# PaperHawk – Container-Image
# Bauen:  docker compose build   (aus /home/paperhawk, siehe deploy/README.md)

# ---- Stufe 1: Weboberfläche bauen (Node wird nur hier gebraucht) ----
FROM node:22-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- Stufe 2: Python-Anwendung ----
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/tmp \
    TZ=Europe/Berlin

# pg_dump für die automatische Sicherung vor Datenbank-Updates (gleiche Hauptversion wie der
# Datenbank-Container: PostgreSQL 17 aus Debian 13)
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md requirements.lock ./
COPY paperhawk ./paperhawk
# genau die getesteten Versionen (requirements.lock), keine ungeprüften Neuerscheinungen
RUN pip install -c requirements.lock . tzdata
COPY profiles ./profiles
COPY --from=frontend /build/dist ./frontend/dist

# Alle veränderlichen Daten liegen im eingebundenen Ordner /paperhawk (= /home/paperhawk)
ENV PAPERHAWK_CONFIG=/paperhawk/config.yaml \
    PAPERHAWK_PROFILES_BUILTIN_DIR=/app/profiles \
    PAPERHAWK_FRONTEND_DIR=/app/frontend/dist
WORKDIR /paperhawk

EXPOSE 8089 8443
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8089/api/health', timeout=4)"

ENTRYPOINT ["paperhawk"]
CMD ["serve"]
