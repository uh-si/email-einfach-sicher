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
      chown -R -h 1000:1000 "$d" || echo "WARNUNG: Besitzrechte von $d konnten nicht vollständig angepasst werden."
    fi
    # Synology legt Ordner teils ohne klassische Rechte (nur ACL) an: Eigentümer braucht Lesen/Schreiben
    find "$d" -xdev \( -type d ! -perm -u=rwx -o -type f ! -perm -u=rw \) -exec chmod u+rwX {} + 2>/dev/null || true
  done
  chmod 750 "${EES_DATA:-/data}" 2>/dev/null || true
  # Der Caddy-Container (eigener Benutzer, ohne Sonderrechte) muss das Caddyfile lesen können
  if [ -d "${EES_CADDY_DIR:-/caddy}" ]; then
    chmod 755 "${EES_CADDY_DIR:-/caddy}" 2>/dev/null || true
    find "${EES_CADDY_DIR:-/caddy}" -xdev -type f ! -perm -o=r -exec chmod a+r {} + 2>/dev/null || true
  fi
  for d in "${EES_DATA:-/data}" "${EES_CADDY_DIR:-/caddy}"; do
    [ -d "$d" ] || continue
    if ! setpriv --reuid=1000 --regid=1000 --init-groups --inh-caps=-all -- sh -c 't="$1/.schreibtest"; : > "$t" && rm -f "$t"' sh "$d" 2>/dev/null; then
      echo "FEHLER: Im Ordner $d kann nicht geschrieben werden. Bitte in der File Station prüfen, ob der Ordner existiert"
      echo "        und nicht schreibgeschützt ist (Eigenschaften > Berechtigung)."
    fi
  done
  exec setpriv --reuid=1000 --regid=1000 --init-groups --inh-caps=-all -- "$@"
fi
exec "$@"
