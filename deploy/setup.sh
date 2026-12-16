#!/usr/bin/env bash
# Richtet /home/paperhawk ein bzw. bringt eine bestehende Einrichtung auf den aktuellen Stand.
# Mehrfach ausführbar; überschreibt keine Einstellungen.
# Aufruf aus /home/paperhawk:  bash app/deploy/setup.sh
set -euo pipefail

BASE="$(cd "$(dirname "$0")/../.." && pwd)"
APP="$BASE/app"
cd "$BASE"

touch .env
chmod 600 .env
# letzte Zeile ohne Zeilenumbruch? Sonst würden neue Einträge angehängt
[ -s .env ] && [ -n "$(tail -c1 .env)" ] && echo >> .env
# Neue Einrichtung: Container laufen als Besitzer von /home/paperhawk
grep -q '^PUID=' .env || echo "PUID=$(stat -c %u "$BASE")" >> .env
grep -q '^PGID=' .env || echo "PGID=$(stat -c %g "$BASE")" >> .env
# maßgeblich ist, was in .env steht – als dieser Benutzer laufen beide Container
OWNER_UID="$(sed -n 's/^PUID=//p' .env | tail -1)"
OWNER_GID="$(sed -n 's/^PGID=//p' .env | tail -1)"

mkdir -p data recordings logs backups profiles/custom postgres
chmod 700 postgres
# auch wenn setup.sh als root läuft: Ordner gehören dem Container-Benutzer (sonst kann z. B.
# die Datenbank ihren Ordner nicht öffnen oder PaperHawk nicht in backups/ schreiben)
chown "$OWNER_UID:$OWNER_GID" data recordings logs backups profiles profiles/custom postgres 2>/dev/null || true
if [ "$OWNER_UID" = "0" ]; then
  # Container als root: PostgreSQL wechselt selbst auf seinen eigenen Benutzer (999 im Image) –
  # ihm muss der Datenbank-Ordner gehören, sonst kommt er nicht hinein
  chown -R 999:999 postgres
fi

[ -f config.yaml ] || { cp "$APP/config.example.yaml" config.yaml; chmod 600 config.yaml; echo "config.yaml angelegt – bitte prüfen"; }
if ! grep -q '^POSTGRES_PASSWORD=' .env; then
  # zufälliges Kennwort nur aus Hex-Zeichen (passt unverändert in die Datenbank-Adresse)
  echo "POSTGRES_PASSWORD=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')" >> .env
  echo ".env: Kennwort für die Datenbank erzeugt"
fi

if [ ! -f docker-compose.yml ]; then
  cp "$APP/deploy/docker-compose.yml" docker-compose.yml
  echo "docker-compose.yml angelegt"
elif ! grep -q 'postgres:' docker-compose.yml; then
  # ältere Fassung ohne Datenbank-Container: neue Fassung übernehmen
  cp docker-compose.yml docker-compose.yml.vor-postgres
  cp "$APP/deploy/docker-compose.yml" docker-compose.yml
  echo "docker-compose.yml auf PostgreSQL umgestellt (alte Fassung: docker-compose.yml.vor-postgres)"
  echo "  Eigene Änderungen (z. B. Ports) bitte von dort übernehmen."
fi

# Browser-Port für HTTPS (ab 0.7.1) in eine vorhandene Fassung eintragen
if ! grep -q '8444' docker-compose.yml && grep -q '"8443:8443"' docker-compose.yml; then
  sed -i 's|^\( *\)- "8443:8443".*$|&\n\1- "8444:8444"   # HTTPS für den Browser (ohne Frage nach Client-Zertifikat)|' docker-compose.yml
  echo "docker-compose.yml: Port 8444 (HTTPS für den Browser) ergänzt"
fi

# angelegte Dateien gehören ebenfalls dem Besitzer (config.yaml liest der Container)
chown "$OWNER_UID:$OWNER_GID" config.yaml .env docker-compose.yml 2>/dev/null || true

echo "Fertig. Als Nächstes:  docker compose up -d --build"
