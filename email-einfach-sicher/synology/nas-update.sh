#!/bin/sh
# =====================================================================
#  email. einfach. sicher. – automatisches Update auf dem Synology NAS
#
#  Einrichtung (einmalig): DSM → Systemsteuerung → Aufgabenplaner → Erstellen →
#  Geplante Aufgabe → Benutzerdefiniertes Script. Benutzer: root, Zeitplan: täglich z. B. 03:30.
#  Unter „Aufgabeneinstellungen“ diesen gesamten Text einfügen (oder: bash /volume1/docker/email-einfach-sicher/nas-update.sh).
#
#  Ablauf: neueste Version auf GitHub suchen → bei Bedarf Versionsnummer in der Compose-Datei anpassen →
#  neue Images laden (auch wöchentliche Sicherheitsupdates) → nur wenn sich etwas geändert hat: Sicherung,
#  Neustart, Prüfung. Startet die neue Version nicht, wird die alte wieder gestartet.
# =====================================================================
DIR="${EES_DIR:-/volume1/docker/email-einfach-sicher}"
API="${EES_RELEASE_API:-https://api.github.com/repos/uh-si/email-einfach-sicher/releases/latest}"
KEEP="${EES_KEEP_BACKUPS:-7}"
LOG="$DIR/update.log"

cd "$DIR" 2>/dev/null || { echo "Ordner $DIR nicht gefunden"; exit 1; }
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 1048576 ]; then tail -n 500 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"; fi
exec >>"$LOG" 2>&1
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }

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

IMG_LINE=$(grep -E '^\s*image:\s*\S*email-einfach-sicher:[0-9]+\.[0-9]+\.[0-9]+\s*$' "$FILE" | head -n1)
REPO=$(echo "$IMG_LINE" | sed -E 's/^\s*image:\s*(\S+):[0-9.]+\s*$/\1/')
CUR=$(echo "$IMG_LINE" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\s*$' | tr -d ' ')
[ -n "$CUR" ] || { log "FEHLER: Versionsnummer in $FILE nicht gefunden (Zeile image: …:1.7.2)"; exit 1; }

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

# Neues Image laden (bei gleicher Version: wöchentlich neu gebautes Image mit Sicherheitsupdates)
OLD_ID=$(docker image inspect -f '{{.Id}}' "$REPO:$CUR" 2>/dev/null)
if ! docker pull -q "$REPO:$TARGET" >/dev/null; then
  log "FEHLER: Image $REPO:$TARGET konnte nicht geladen werden. Nichts geändert."; exit 1
fi
NEW_ID=$(docker image inspect -f '{{.Id}}' "$REPO:$TARGET" 2>/dev/null)
$DC -f "$FILE" pull -q caddy clamav >/dev/null 2>&1 || true

RUNNING_ID=$(docker inspect -f '{{.Image}}' "$($DC -f "$FILE" ps -q app 2>/dev/null | head -n1)" 2>/dev/null)
if [ "$TARGET" = "$CUR" ] && [ "$NEW_ID" = "${RUNNING_ID:-$OLD_ID}" ]; then
  $DC -f "$FILE" up -d --remove-orphans >/dev/null 2>&1   # Caddy/ClamAV ggf. aktualisieren
  log "Version $CUR ist aktuell."
  exit 0
fi

log "Sicherung vor dem Update ..."
if ! $DC -f "$FILE" exec -T -u 1000 app python -m ees.cli backup "$KEEP"; then
  log "FEHLER: Sicherung fehlgeschlagen – Update abgebrochen."; exit 1
fi

cp -p "$FILE" "$FILE.vor-update"
if [ "$TARGET" != "$CUR" ]; then
  sed -i -E "s#^(\s*image:\s*\S*email-einfach-sicher:)$CUR(\s*)\$#\1$TARGET\2#" "$FILE"
fi
log "Starte Version $TARGET ..."
$DC -f "$FILE" up -d --remove-orphans

ok=0
for _ in $(seq 1 60); do
  st=$(docker inspect -f '{{.State.Health.Status}}' "$($DC -f "$FILE" ps -q app | head -n1)" 2>/dev/null)
  [ "$st" = "healthy" ] && { ok=1; break; }
  [ "$st" = "unhealthy" ] && break
  sleep 5
done
if [ $ok = 1 ]; then
  log "Update erfolgreich: Version $TARGET läuft."
  rm -f "$DIR/.update-fehlgeschlagen"
  rm -f "$FILE.vor-update"
  docker image prune -f >/dev/null 2>&1 || true
  exit 0
fi
log "FEHLER: Version $TARGET startet nicht – stelle $CUR wieder her."
[ "$TARGET" != "$CUR" ] && echo "$TARGET" > "$DIR/.update-fehlgeschlagen"
mv "$FILE.vor-update" "$FILE"
$DC -f "$FILE" up -d --remove-orphans
log "Version $CUR läuft wieder. Die Sicherung liegt in data/sicherungen. Bitte Protokoll prüfen: $LOG"
exit 1
