#!/usr/bin/env bash
# email. einfach. sicher. aktualisieren: neue Version entpacken und im entpackten Ordner  sudo bash update.sh  ausführen.
# Daten, Einstellungen und die Datei .env bleiben erhalten.
set -euo pipefail
TARGET=/opt/email-einfach-sicher
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "$(id -u)" -eq 0 ] || { echo "Bitte mit sudo starten: sudo bash update.sh"; exit 1; }
[ -f "$TARGET/.env" ] || { echo "Keine Installation in $TARGET gefunden – bitte install.sh verwenden."; exit 1; }
CLAMCONF_OLD=$(sha256sum "$TARGET/clamav/clamd.conf" 2>/dev/null | cut -d' ' -f1 || true)
if [ "$SRC" != "$TARGET" ]; then
  echo "==> Sicherung vor dem Update ..."
  bash "$TARGET/backup.sh" --config-only || echo "[Hinweis] Sicherung fehlgeschlagen – Update wird trotzdem fortgesetzt."
  for item in app clamav docker-compose.yml install.sh update.sh backup.sh manage.sh VERSION ANLEITUNG.md README.md; do
    [ -e "$SRC/$item" ] || continue
    rm -rf "${TARGET:?}/$item"
    cp -a "$SRC/$item" "$TARGET/"
  done
fi
cd "$TARGET"
echo "==> Baue und starte neu ..."
docker compose pull --ignore-buildable 2>/dev/null || docker compose pull caddy clamav 2>/dev/null || true
docker compose up -d --build --remove-orphans
# Geänderte Virenscanner-Einstellungen werden erst nach einem Neustart des Scanners wirksam
if [ "$(sha256sum clamav/clamd.conf 2>/dev/null | cut -d' ' -f1)" != "$CLAMCONF_OLD" ] && \
   [ -n "$(docker compose ps -q clamav 2>/dev/null)" ]; then
  docker compose restart clamav >/dev/null 2>&1 || true
fi
docker image prune -f >/dev/null 2>&1 || true
echo "==> Warte auf den Start ..."
for _ in $(seq 1 60); do
  if docker compose exec -T app python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)" >/dev/null 2>&1; then
    echo "==> Fertig. Die Anwendung läuft in Version $(cat VERSION 2>/dev/null)."; echo "UPDATE_OK=1"; exit 0
  fi
  sleep 2
done
echo "[Warnung] Die Anwendung antwortet nicht. Protokoll: cd $TARGET && docker compose logs app"; exit 1
