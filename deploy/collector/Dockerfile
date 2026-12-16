# PaperHawk-Sammler – schlankes Image ohne Weboberfläche und Datenbank (läuft auch auf Raspberry Pi / arm64)
# Bauen: docker compose build   (aus /opt/paperhawk-sammler, siehe deploy/collector/README.md)
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/tmp \
    TZ=Europe/Berlin \
    PAPERHAWK_COLLECTOR_DIR=/data

WORKDIR /app
COPY pyproject.toml README.md requirements.lock ./
COPY paperhawk ./paperhawk
# genau die getesteten Versionen (requirements.lock), keine ungeprüften Neuerscheinungen
RUN pip install -c requirements.lock . tzdata

WORKDIR /data
ENTRYPOINT ["paperhawk"]
CMD ["collector", "run"]
