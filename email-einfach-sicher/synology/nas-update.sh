#!/bin/sh
# =====================================================================
#  email. einfach. sicher. – automatisches Update auf dem Synology NAS
#
#  Einrichtung (einmalig): DSM → Systemsteuerung → Aufgabenplaner → Erstellen →
#  Geplante Aufgabe → Benutzerdefiniertes Script. Benutzer: root, Zeitplan: täglich z. B. 03:30.
#  Unter „Aufgabeneinstellungen“: sh /volume1/docker/email-einfach-sicher/nas-update.sh
#  (volume1 durch das Volume ersetzen, auf dem Ihr Ordner docker liegt, z. B. volume2).
#
#  Ablauf: neueste Version auf GitHub suchen → bei Bedarf Versionsnummer in der Compose-Datei anpassen →
#  neue Images laden (auch wöchentliche Sicherheitsupdates) → nur wenn sich etwas geändert hat: Sicherung,
#  Neustart, Prüfung. Startet die neue Version nicht, wird die alte wieder gestartet.
# =====================================================================
# Projektordner: der Ordner dieses Skripts, sonst /volumeN/docker/email-einfach-sicher (erstes gefundenes Volume)
DIR="${EES_DIR:-}"
if [ -z "$DIR" ]; then
  HERE=$(cd "$(dirname "$0")" 2>/dev/null && pwd)
  for f in compose.yaml compose.yml docker-compose.yml docker-compose.yaml; do
    [ -n "$HERE" ] && [ -f "$HERE/$f" ] && { DIR=$HERE; break; }
  done
fi
if [ -z "$DIR" ]; then
  for v in /volume*/docker/email-einfach-sicher; do [ -d "$v" ] && { DIR=$v; break; }; done
fi
[ -n "$DIR" ] || { echo "Projektordner docker/email-einfach-sicher nicht gefunden"; exit 1; }
# Der DSM-Aufgabenplaner kennt nicht immer alle Pfade (docker liegt unter /usr/local/bin)
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/syno/sbin:/usr/syno/bin:$PATH"
API="${EES_RELEASE_API:-https://api.github.com/repos/uh-si/email-einfach-sicher/releases/latest}"
KEEP="${EES_KEEP_BACKUPS:-7}"
LOG="$DIR/update.log"

cd "$DIR" 2>/dev/null || { echo "Ordner $DIR nicht gefunden"; exit 1; }
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 1048576 ]; then tail -n 500 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"; fi
# Ausführliche Ausgabe (auch von docker) nach update.log; die Meldungen von log() zusätzlich auf die
# ursprüngliche Ausgabe, damit sie in der E-Mail bzw. im Ergebnis des DSM-Aufgabenplaners erscheinen.
exec 3>&1
exec >>"$LOG" 2>&1
log() { _m="$(date '+%Y-%m-%d %H:%M:%S') $*"; echo "$_m"; echo "$_m" >&3; }
log "nas-update.sh gestartet (Ordner $DIR)"

# Nur ein Lauf gleichzeitig (Sperre wird nach 3 Stunden als veraltet betrachtet)
LOCK="$DIR/.update.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  if [ -n "$(find "$LOCK" -maxdepth 0 -mmin +180 2>/dev/null)" ]; then rm -rf "$LOCK"; mkdir "$LOCK" || exit 0
  else log "Ein anderes Update läuft noch – übersprungen."; exit 0; fi
fi
trap 'rm -rf "$LOCK"' EXIT INT TERM

if docker compose version >/dev/null 2>&1; then DC="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then DC="docker-compose"
else log "FEHLER: docker compose nicht gefunden (Container Manager installiert?)"; exit 1; fi

FILE=""
for f in compose.yaml compose.yml docker-compose.yml docker-compose.yaml; do [ -f "$f" ] && { FILE=$f; break; }; done
[ -n "$FILE" ] || { log "FEHLER: keine Compose-Datei in $DIR"; exit 1; }

# tr -d '\r': Compose-Dateien, die unter Windows oder im Container Manager bearbeitet wurden, haben oft CRLF-Zeilenenden
IMG_LINE=$(tr -d '\r' < "$FILE" | grep -E '^\s*image:\s*\S*email-einfach-sicher:[0-9]+\.[0-9]+\.[0-9]+\s*$' | head -n1)
REPO=$(echo "$IMG_LINE" | sed -E 's/^\s*image:\s*(\S+):[0-9.]+\s*$/\1/')
CUR=$(echo "$IMG_LINE" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\s*$' | tr -d ' \t\r')
echo "$CUR" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+$' || CUR=""
[ -n "$CUR" ] || { log "FEHLER: Versionsnummer in $FILE nicht gefunden (Zeile image: …:1.7.2)"; exit 1; }
echo "$REPO" | grep -qE '^[a-z0-9.:/_-]+$' || { log "FEHLER: Image-Name in $FILE nicht lesbar: $REPO"; exit 1; }

newer() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -n1)" = "$1" ]; }
fetch() { if command -v curl >/dev/null 2>&1; then curl -fsSL --max-time 30 "$1"; else wget -q -T 30 -O - "$1"; fi; }
LATEST=$(fetch "$API" 2>/dev/null \
  | grep -oE '"tag_name"\s*:\s*"v?[0-9]+\.[0-9]+\.[0-9]+"' | head -n1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')
TARGET=$CUR
if [ -z "$LATEST" ]; then
  log "Hinweis: GitHub nicht erreichbar – prüfe nur Sicherheitsupdates für $CUR."
elif newer "$LATEST" "$CUR"; then
  if [ "$(cat "$DIR/.update-fehlgeschlagen" 2>/dev/null)" = "$LATEST" ]; then
    log "Version $LATEST ist beim letzten Versuch nicht gestartet – wird übersprungen, bis eine neuere erscheint."
  else
    TARGET=$LATEST
    log "Neue Version gefunden: $CUR → $LATEST"
  fi
fi

# Laufendes Image merken: Ein Rücksprung geht so immer auf genau diesen Stand, auch bei gleicher Versionsnummer
RUNNING_ID=$(docker inspect -f '{{.Image}}' "$($DC -f "$FILE" ps -q app 2>/dev/null | head -n1)" 2>/dev/null)
[ -n "$RUNNING_ID" ] || RUNNING_ID=$(docker image inspect -f '{{.Id}}' "$REPO:$CUR" 2>/dev/null)
[ -n "$RUNNING_ID" ] && docker tag "$RUNNING_ID" "$REPO:vor-update" 2>/dev/null

# Neues Image laden (bei gleicher Version: wöchentlich neu gebautes Image mit Sicherheitsupdates)
if ! docker pull -q "$REPO:$TARGET" >/dev/null; then
  log "FEHLER: Image $REPO:$TARGET konnte nicht geladen werden. Nichts geändert."; exit 1
fi
NEW_ID=$(docker image inspect -f '{{.Id}}' "$REPO:$TARGET" 2>/dev/null)
$DC -f "$FILE" pull -q caddy clamav >/dev/null 2>&1 || true

if [ "$TARGET" = "$CUR" ] && [ "$NEW_ID" = "$RUNNING_ID" ]; then
  $DC -f "$FILE" up -d --remove-orphans >/dev/null 2>&1   # Caddy/ClamAV ggf. aktualisieren
  log "Version $CUR ist aktuell."
  exit 0
fi
if [ "$TARGET" = "$CUR" ] && [ "$(cat "$DIR/.update-fehlgeschlagen-image" 2>/dev/null)" = "$NEW_ID" ]; then
  [ -n "$RUNNING_ID" ] && docker tag "$RUNNING_ID" "$REPO:$CUR"
  log "Neubau von $CUR ist beim letzten Versuch nicht gestartet – wird übersprungen."
  exit 0
fi

log "Sicherung vor dem Update ..."
if ! OUT=$($DC -f "$FILE" exec -T -u 1000 app python -m ees.cli backup "$KEEP"); then
  echo "$OUT"
  [ -n "$RUNNING_ID" ] && docker tag "$RUNNING_ID" "$REPO:$CUR"
  log "FEHLER: Sicherung fehlgeschlagen – Update abgebrochen."; exit 1
fi
BACKUP=$(echo "$OUT" | sed -n 's/^BACKUP_FILE=//p' | tail -n1)
log "Sicherung: $BACKUP"

cp -p "$FILE" "$FILE.vor-update"
if [ "$TARGET" != "$CUR" ]; then
  sed -i -E "s#^(\s*image:\s*\S*email-einfach-sicher:)$CUR(\s*)\$#\1$TARGET\2#" "$FILE"
fi
log "Starte Version $TARGET ..."
$DC -f "$FILE" up -d --remove-orphans

wait_healthy() {
  for _ in $(seq 1 60); do
    st=$(docker inspect -f '{{.State.Health.Status}}' "$($DC -f "$FILE" ps -q app | head -n1)" 2>/dev/null)
    [ "$st" = "healthy" ] && return 0
    [ "$st" = "unhealthy" ] && return 1
    sleep 5
  done
  return 1
}
if wait_healthy; then
  log "Update erfolgreich: Version $TARGET läuft."
  if [ "$TARGET" != "$CUR" ]; then rm -f "$DIR/.update-fehlgeschlagen"; fi
  rm -f "$DIR/.update-fehlgeschlagen-image" "$FILE.vor-update"
  docker rmi "$REPO:vor-update" >/dev/null 2>&1 || true
  docker image prune -f >/dev/null 2>&1 || true
  exit 0
fi

log "FEHLER: Version $TARGET startet nicht – stelle den vorherigen Stand wieder her."
if [ "$TARGET" != "$CUR" ]; then echo "$TARGET" > "$DIR/.update-fehlgeschlagen"; else echo "$NEW_ID" > "$DIR/.update-fehlgeschlagen-image"; fi
$DC -f "$FILE" stop app >/dev/null 2>&1
[ -n "$RUNNING_ID" ] && docker tag "$RUNNING_ID" "$REPO:$CUR"
mv "$FILE.vor-update" "$FILE"
if [ "$TARGET" != "$CUR" ] && [ -n "$BACKUP" ]; then
  # Die neue Version kann die Datenbank bereits umgestellt haben: Daten auf den Stand vor dem Update zurücksetzen
  if $DC -f "$FILE" run --rm --no-deps -T -u 1000 --entrypoint python app -c \
      "import sys; from pathlib import Path; from ees import restore; restore.stage(Path('/data'), Path(sys.argv[1]))" \
      "$BACKUP"; then
    log "Daten werden auf den Stand vor dem Update zurückgesetzt (Sicherung $BACKUP)."
  else
    log "WARNUNG: Zurücksetzen der Daten fehlgeschlagen – bitte Protokoll prüfen."
  fi
fi
$DC -f "$FILE" up -d --remove-orphans
if wait_healthy; then
  log "Version $CUR läuft wieder. Bitte Protokoll prüfen: $LOG"
else
  log "FEHLER: Auch Version $CUR startet nicht. Bitte im Container Manager das Protokoll von …-app-1 prüfen."
fi
exit 1
