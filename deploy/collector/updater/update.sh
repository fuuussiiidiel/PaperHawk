#!/usr/bin/env bash
# PaperHawk-Sammler – Update-Dienst (läuft als root auf dem Gerät, gestartet von systemd).
#
# Der Sammler-Container legt nur eine Anforderung ab (data/update-request = Commit-Kennung des
# Servers). Dieses Skript prüft sie und aktualisiert – der Server kann dabei keinen eigenen Code
# einschleusen:
#   * Kennung muss ein Commit im offiziellen Repository sein (Zweig main, per git fetch geholt)
#   * nur vorwärts: ein älterer Stand als der installierte wird abgelehnt (kein Downgrade)
# Aufruf ohne Argument: Anforderung abarbeiten. Mit --status: nur den Stand melden.
set -uo pipefail

main() {
  local base app data req target
  base="${PAPERHAWK_SAMMLER_DIR:-$(cd "$(dirname "$(readlink -f "$0")")/../../../.." && pwd)}"
  app="$base/app"
  data="$base/data"
  req="$data/update-request"

  if [ "${1:-}" = "--status" ]; then
    write_version "$base" "null" "" "Update-Dienst eingerichtet"
    return 0
  fi
  [ -f "$req" ] || return 0
  target=$(tr -dc '0-9a-f' < "$req" | head -c 40)
  rm -f "$req"

  if [ "${#target}" -ne 40 ]; then
    write_version "$base" "false" "$target" "Ungültige Anforderung"; return 1
  fi
  if ! git -C "$app" fetch -q origin 2>>"$data/update.log"; then
    write_version "$base" "false" "$target" "git fetch fehlgeschlagen (Netz/Repository erreichbar?) – data/update.log"; return 1
  fi
  if ! git -C "$app" merge-base --is-ancestor "$target" origin/main 2>/dev/null; then
    write_version "$base" "false" "$target" "Stand nicht im offiziellen Repository (main) – abgelehnt"; return 1
  fi
  if ! git -C "$app" merge-base --is-ancestor HEAD "$target" 2>/dev/null; then
    write_version "$base" "false" "$target" "Stand ist älter als der installierte – abgelehnt (kein Downgrade)"; return 1
  fi
  if [ "$(git -C "$app" rev-parse HEAD)" != "$target" ]; then
    if ! git -C "$app" checkout -q -B main "$target" 2>>"$data/update.log"; then
      write_version "$base" "false" "$target" "git checkout fehlgeschlagen – data/update.log"; return 1
    fi
    git -C "$app" branch -q --set-upstream-to=origin/main main 2>/dev/null || true
  fi
  echo "=== $(date -Is) Aktualisierung auf $target" >> "$data/update.log"
  # --pull: auch das Betriebssystem im Container bekommt dabei seine Sicherheitsupdates
  if ! (cd "$base" && docker compose build --pull && docker compose up -d) >> "$data/update.log" 2>&1; then
    write_version "$base" "false" "$target" "Bauen/Starten fehlgeschlagen – data/update.log"; return 1
  fi
  write_version "$base" "true" "$target" "aktualisiert"
}

write_version() {  # base ok target message
  local base=$1 ok=$2 target=$3 message commit result owner
  commit=$(git -C "$base/app" rev-parse HEAD 2>/dev/null || true)
  message=$(printf '%s' "$4" | tr -d '"\\\n' | head -c 300)
  result=null
  if [ "$ok" != "null" ]; then
    result=$(printf '{"ok": %s, "target": "%s", "message": "%s", "time": "%s"}' "$ok" "$target" "$message" "$(date -Is)")
  fi
  printf '{"commit": "%s", "updater": true, "result": %s}\n' "$commit" "$result" > "$base/data/version.json.tmp"
  mv "$base/data/version.json.tmp" "$base/data/version.json"
  owner=$(stat -c '%u:%g' "$base/data")  # dem Sammler (Container-Benutzer) lesbar
  chown "$owner" "$base/data/version.json" 2>/dev/null || true
  chmod 640 "$base/data/version.json" 2>/dev/null || true
}

main "$@"; exit $?
