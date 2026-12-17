#!/usr/bin/env bash
# =====================================================================
#  email. einfach. sicher. – Datensicherung
#
#  sudo bash /opt/email-einfach-sicher/backup.sh                 Vollsicherung (alles, inkl. übertragener Dateien)
#  sudo bash /opt/email-einfach-sicher/backup.sh --config-only   Nur das Unverzichtbare: Hauptschlüssel (.env),
#                                                     Datenbank (Benutzer, Einstellungen, Adressbuch,
#                                                     Vorlagen, Protokoll), Logo, Webserver-Konfiguration
#
#  Ergebnis: /opt/email-einfach-sicher/backups/sicherung-<Datum>[-config].tar.gz
#  Ältere Sicherungen werden nach KEEP_DAYS Tagen (Standard 7) gelöscht.
#  Die tägliche automatische Sicherung wird mit  manage.sh autobackup on  eingeschaltet
#  (oder im Installationsprogramm unter "Sicherung").
# =====================================================================
set -euo pipefail
TARGET=${EES_DIR:-/opt/email-einfach-sicher}
KEEP_DAYS=${KEEP_DAYS:-7}
MODE=full
[ "${1:-}" = "--config-only" ] && MODE=config
cd "$TARGET"
[ -f .env ] || { echo "Keine Installation in $TARGET gefunden." >&2; exit 1; }
mkdir -p backups
chmod 700 backups
STAMP=$(date +%Y-%m-%d_%H-%M-%S)
SUFFIX=""; [ "$MODE" = config ] && SUFFIX="-config"
OUT="backups/sicherung-$STAMP$SUFFIX.tar.gz"

# konsistente Kopie der Datenbank im laufenden Betrieb
rm -f data/ees-backup.db
if docker compose exec -T app python -c "
import sqlite3
src = sqlite3.connect('/data/ees.db'); dst = sqlite3.connect('/data/ees-backup.db')
src.backup(dst); dst.close(); src.close()" >/dev/null 2>&1; then
  :
elif [ -f data/ees.db ]; then
  # Programm läuft nicht -> Datei kann direkt kopiert werden
  cp data/ees.db data/ees-backup.db
  [ -f data/ees.db-wal ] && echo "[Hinweis] Datenbank-Journal vorhanden, Programm war nicht sauber beendet." >&2
else
  echo "Keine Datenbank gefunden." >&2; exit 1
fi

# genug Platz? (Schätzung: Größe der zu sichernden Daten + 10 %)
NEED_KB=$(du -sk --exclude=uploads --exclude=maildebug $( [ "$MODE" = config ] && echo --exclude=files ) data 2>/dev/null | cut -f1)
FREE_KB=$(df -Pk backups | awk 'NR==2 {print $4}')
if [ -n "$NEED_KB" ] && [ -n "$FREE_KB" ] && [ $((NEED_KB + NEED_KB / 10 + 102400)) -gt "$FREE_KB" ]; then
  rm -f data/ees-backup.db
  echo "FEHLER: Nicht genug Speicherplatz für die Sicherung (benötigt ca. $((NEED_KB / 1024)) MB, frei $((FREE_KB / 1024)) MB)." >&2
  echo "Tipp: Konfigurationssicherung verwenden oder alte Sicherungen löschen." >&2
  exit 1
fi

EXCL=(--exclude='data/ees.db' --exclude='data/ees.db-wal' --exclude='data/ees.db-shm'
      --exclude='data/uploads' --exclude='data/maildebug')
[ "$MODE" = config ] && EXCL+=(--exclude='data/files')
VERSION_FILE=""; [ -f VERSION ] && VERSION_FILE=VERSION
umask 077
tar "${EXCL[@]}" -czf "$OUT" .env caddy data $VERSION_FILE
rm -f data/ees-backup.db
find backups -maxdepth 1 -name 'sicherung-*.tar.gz' -mtime +"$KEEP_DAYS" -delete
SIZE=$(du -h "$OUT" | cut -f1)
echo "Sicherung erstellt: $TARGET/$OUT ($SIZE)"
echo "BACKUP_FILE=$TARGET/$OUT"
