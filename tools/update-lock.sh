#!/usr/bin/env bash
# Laufzeit-Abhängigkeiten auf den neuesten Stand bringen und requirements.lock neu schreiben.
# Prüft danach mit pip-audit auf bekannte Schwachstellen. Anschließend Tests laufen lassen!
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
python3 -m venv "$tmp/venv"
"$tmp/venv/bin/pip" install -q --upgrade pip
"$tmp/venv/bin/pip" install -q . tzdata
{
  echo "# Getestete Versionen der Laufzeit-Abhängigkeiten – Docker-Builds installieren genau diese."
  echo "# Aktualisieren: tools/update-lock.sh (prüft dabei auch auf bekannte Schwachstellen)."
  "$tmp/venv/bin/pip" freeze --exclude-editable | grep -vi "^paperhawk"
} > requirements.lock
"$tmp/venv/bin/pip" install -q pip-audit
"$tmp/venv/bin/pip-audit" -r requirements.lock --progress-spinner off
echo "requirements.lock aktualisiert – jetzt Tests ausführen und committen."
