#!/bin/sh
# email. einfach. sicher. – Startskript des Containers.
# Normalfall (ZIP-Installation): läuft bereits als Benutzer "app" und startet das Programm direkt.
# Fertiges Image auf einem NAS (user: "0:0" in der Compose-Datei): Die Ordner auf dem NAS gehören oft einem
# anderen Benutzer. Dann einmalig die Besitzrechte anpassen und anschließend ohne Root-Rechte weiterlaufen.
set -e
if [ "$(id -u)" = "0" ]; then
  for d in "${EES_DATA:-/data}" "${EES_CADDY_DIR:-/caddy}"; do
    [ -d "$d" ] || continue
    if [ "$(stat -c %u "$d")" != "1000" ] || [ -n "$(find "$d" -xdev ! -uid 1000 -print -quit 2>/dev/null)" ]; then
      echo "Passe Besitzrechte von $d an ..."
      chown -R -h 1000:1000 "$d"
    fi
    # Synology legt Ordner teils ohne klassische Rechte (nur ACL) an: Eigentümer braucht Lesen/Schreiben
    find "$d" -xdev \( -type d ! -perm -u=rwx -o -type f ! -perm -u=rw \) -exec chmod u+rwX {} + 2>/dev/null || true
  done
  chmod 750 "${EES_DATA:-/data}" 2>/dev/null || true
  # Ablage für Sicherungen (per File Station befüllt): nur lesbar machen, Besitzer bleibt der NAS-Benutzer
  R="${EES_RESTORE_DIR:-/restore}"
  if [ -d "$R" ]; then
    # Von Docker selbst angelegt (gehört root): beschreibbar machen, damit man per File Station Dateien ablegen kann
    [ "$(stat -c %u "$R")" = "0" ] && chmod 0777 "$R" 2>/dev/null
    chmod -R -f a+rX "$R" 2>/dev/null || true
  fi
  exec setpriv --reuid=1000 --regid=1000 --init-groups --inh-caps=-all -- "$@"
fi
exec "$@"
