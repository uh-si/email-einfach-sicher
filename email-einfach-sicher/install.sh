#!/usr/bin/env bash
# =====================================================================
#  email. einfach. sicher. – Installationsprogramm für Ubuntu Server (22.04 / 24.04)
#
#  Aufruf (im entpackten Ordner):   sudo bash install.sh [--http-port 80] [--https-port 443]
#
#  Bequemer geht es mit dem grafischen Installationsprogramm
#  (email-einfach-sicher-installer), das sich per SSH mit dem Server verbindet.
#
#  Das Skript installiert Docker, richtet die Anwendung unter /opt/email-einfach-sicher
#  ein und startet alles. Die weitere Einrichtung (Domain, Zertifikat,
#  Administrator, Microsoft 365, Branding) erfolgt im Webbrowser.
# =====================================================================
set -euo pipefail

TARGET=/opt/email-einfach-sicher
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
info() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[Hinweis]\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m[Fehler]\033[0m %s\n' "$*"; exit 1; }

HTTP_PORT=""; HTTPS_PORT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --http-port)  HTTP_PORT=${2:-}; shift 2 ;;
    --https-port) HTTPS_PORT=${2:-}; shift 2 ;;
    *) fail "Unbekannte Option: $1" ;;
  esac
done

[ "$(id -u)" -eq 0 ] || fail "Bitte mit sudo starten:  sudo bash install.sh"
[ -f "$SRC/docker-compose.yml" ] || fail "docker-compose.yml nicht gefunden – bitte im entpackten Ordner email-einfach-sicher starten."

if ! grep -qi ubuntu /etc/os-release 2>/dev/null; then
  warn "Dieses Skript ist für Ubuntu gedacht. Auf anderen Systemen kann es zu Problemen kommen."
fi

# ------------------------------------------------------------------ Ports
valid_port() { [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -ge 1 ] && [ "$1" -le 65535 ]; }
if [ -f "$TARGET/.env" ]; then
  OLD_HTTP=$(grep -E '^EES_HTTP_PORT=' "$TARGET/.env" | cut -d= -f2-)
  OLD_HTTPS=$(grep -E '^EES_HTTPS_PORT=' "$TARGET/.env" | cut -d= -f2-)
fi
HTTP_PORT=${HTTP_PORT:-${OLD_HTTP:-80}}
HTTPS_PORT=${HTTPS_PORT:-${OLD_HTTPS:-443}}
valid_port "$HTTP_PORT" && valid_port "$HTTPS_PORT" || fail "Ungültige Portnummer."
[ "$HTTP_PORT" != "$HTTPS_PORT" ] || fail "HTTP- und HTTPS-Port müssen verschieden sein."
if [ ! -f "$TARGET/.env" ]; then
  port_listening() {
    if command -v ss >/dev/null 2>&1; then ss -Hltn "sport = :$1" 2>/dev/null | grep -q .; return; fi
    local hex; hex=$(printf '%04X' "$1")
    awk -v h="$hex" '$4=="0A" { n=split($2,a,":"); if (a[n]==h) f=1 } END { exit !f }' $(ls /proc/net/tcp /proc/net/tcp6 2>/dev/null)
  }
  for p in "$HTTP_PORT" "$HTTPS_PORT"; do
    if port_listening "$p"; then
      WHO=$(ss -Hltnp "sport = :$p" 2>/dev/null | grep -oE 'users:\(\("[^"]+' | head -n1 | cut -d'"' -f2)
      fail "Port $p ist bereits belegt (${WHO:-unbekanntes Programm}). Bitte andere Ports wählen, z. B.:  sudo bash install.sh --http-port 8080 --https-port 8443"
    fi
  done
fi
info "Ports: HTTP $HTTP_PORT, HTTPS $HTTPS_PORT"

# ------------------------------------------------------------------ Docker
info "Prüfe Docker ..."
export DEBIAN_FRONTEND=noninteractive
if ! command -v docker >/dev/null 2>&1; then
  info "Installiere Docker (das kann einige Minuten dauern) ..."
  apt-get -o DPkg::Lock::Timeout=900 update -qq
  apt-get -o DPkg::Lock::Timeout=900 install -y -qq ca-certificates curl openssl >/dev/null
  if ! apt-get -o DPkg::Lock::Timeout=900 install -y -qq docker.io docker-compose-v2 >/dev/null 2>&1; then
    warn "Docker aus den Ubuntu-Paketquellen nicht verfügbar – verwende das offizielle Docker-Installationsskript."
    curl -fsSL https://get.docker.com | sh
  fi
fi
systemctl enable --now docker >/dev/null 2>&1 || true
docker compose version >/dev/null 2>&1 || {
  apt-get -o DPkg::Lock::Timeout=900 install -y -qq docker-compose-v2 >/dev/null 2>&1 || apt-get -o DPkg::Lock::Timeout=900 install -y -qq docker-compose-plugin >/dev/null 2>&1 || true
}
docker compose version >/dev/null 2>&1 || fail "Docker Compose konnte nicht installiert werden."
command -v openssl >/dev/null 2>&1 || apt-get -o DPkg::Lock::Timeout=900 install -y -qq openssl >/dev/null

# ------------------------------------------------------------------ Dateien kopieren
info "Kopiere Programmdateien nach $TARGET ..."
mkdir -p "$TARGET"
if [ "$SRC" != "$TARGET" ]; then
  for item in app clamav docker-compose.yml install.sh update.sh backup.sh manage.sh VERSION ANLEITUNG.md README.md; do
    [ -e "$SRC/$item" ] || continue
    rm -rf "${TARGET:?}/$item"
    cp -a "$SRC/$item" "$TARGET/"
  done
fi
cd "$TARGET"
mkdir -p data caddy backups

# ------------------------------------------------------------------ Konfiguration (.env)
if [ ! -f .env ]; then
  info "Erzeuge Konfiguration mit zufälligen Schlüsseln ..."
  SECRET=$(openssl rand -base64 48 | tr -d '\n')
  CODE=$(openssl rand -hex 6 | tr 'a-f' 'A-F' | sed 's/\(....\)/\1-/g; s/-$//')
  MEM_KB=$(awk '/MemTotal/ {print $2}' /proc/meminfo)
  if [ "${MEM_KB:-0}" -ge 3000000 ]; then
    CLAM=1; PROFILES="clamav"
  else
    CLAM=0; PROFILES=""
    warn "Weniger als 3 GB Arbeitsspeicher – der Virenscanner (ClamAV) wird nicht installiert."
  fi
  TZ_NAME=$(timedatectl show -p Timezone --value 2>/dev/null || echo "Europe/Berlin")
  cat > .env <<ENV
# email. einfach. sicher. – automatisch erzeugt. Diese Datei sicher aufbewahren (enthält den Hauptschlüssel)!
EES_SECRET_KEY=$SECRET
EES_SETUP_CODE=$CODE
EES_CLAMAV=$CLAM
COMPOSE_PROFILES=$PROFILES
TZ=$TZ_NAME
ENV
  chmod 600 .env
fi
set_env() { if grep -qE "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi; }
set_env EES_HTTP_PORT "$HTTP_PORT"
set_env EES_HTTPS_PORT "$HTTPS_PORT"
# shellcheck disable=SC1091
SETUP_CODE=$(grep '^EES_SETUP_CODE=' .env | cut -d= -f2-)

if [ ! -f caddy/Caddyfile ]; then
  cat > caddy/Caddyfile <<'CADDY'
# Startkonfiguration – wird im Einrichtungsassistenten automatisch ersetzt.
:80 {
    reverse_proxy app:8000 {
        flush_interval -1
    }
}
CADDY
fi
chown -R 1000:1000 data caddy
chmod 750 data

# ------------------------------------------------------------------ Firewall
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  info "Öffne Ports $HTTP_PORT und $HTTPS_PORT in der Firewall (ufw) ..."
  ufw allow "$HTTP_PORT/tcp" >/dev/null; ufw allow "$HTTPS_PORT/tcp" >/dev/null; ufw allow "$HTTPS_PORT/udp" >/dev/null
fi

# ------------------------------------------------------------------ Start
info "Baue und starte die Anwendung (beim ersten Mal einige Minuten) ..."
docker compose up -d --build --remove-orphans

info "Warte auf den Start ..."
for _ in $(seq 1 60); do
  if docker compose exec -T app python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)" >/dev/null 2>&1; then
    OK=1; break
  fi
  sleep 2
done
if [ "${OK:-0}" != 1 ]; then
  docker compose logs --tail 25 app 2>&1 | sed 's/^/    /' || true
  fail "Die Anwendung startet nicht (Meldungen oben). Bitte das Protokoll an den Support geben: cd $TARGET && docker compose logs app"
fi
echo "INSTALL_OK=1"

SUF=""; [ "$HTTP_PORT" != 80 ] && SUF=":$HTTP_PORT"
IPS=$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.' | head -3 | tr '\n' ' ')
PUBLIC_IP=$(curl -4 -fs --max-time 5 https://api.ipify.org 2>/dev/null || true)

echo
bold "=================================================================="
bold "  email. einfach. sicher. ist installiert!"
bold "=================================================================="
echo
echo "  Öffnen Sie jetzt im Browser den Einrichtungsassistenten:"
for ip in $IPS; do echo "      http://$ip$SUF/setup"; done
[ -n "$PUBLIC_IP" ] && echo "      http://$PUBLIC_IP$SUF/setup   (öffentliche IP-Adresse)"
echo
bold "  Einrichtungscode:   $SETUP_CODE"
echo
echo "SETUP_CODE=$SETUP_CODE"
echo "  Der Code steht auch in $TARGET/.env (Zeile EES_SETUP_CODE)."
echo "  Wichtig: Sichern Sie die Datei $TARGET/.env an einem sicheren Ort."
echo
