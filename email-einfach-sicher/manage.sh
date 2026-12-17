#!/usr/bin/env bash
# =====================================================================
#  email. einfach. sicher. – Verwaltung (wird vom grafischen Installationsprogramm benutzt,
#  kann aber auch direkt aufgerufen werden):
#
#  sudo bash /opt/email-einfach-sicher/manage.sh <Befehl>
#
#    info                       Status als key=value
#    portcheck <http> <https>   Prüft, ob Ports frei sind
#    ports <http> <https>       Ports ändern
#    clamav on|off              Virenscanner ein-/ausschalten
#    autobackup on [HH:MM] [config|full] | off   Tägliche Sicherung
#    autoupdates on|off         Automatische Sicherheitsupdates von Ubuntu
#    firewall on|off            Firewall (ufw) mit SSH + Ports der Anwendung
#    backup [--config-only]     Sicherung erstellen
#    list-backups               Vorhandene Sicherungen
#    delete-backup <datei>      Sicherung löschen
#    restore <datei>            Sicherung wiederherstellen (auch Umzug auf neuen Server)
#    logs [zeilen]              Protokoll der Dienste
#    restart                    Dienste neu starten
#    users | reset-2fa <mail> | reset-link <mail> | unlock <mail>
#    ip-access <ip>             Notfall: Weboberfläche über http://<ip> erreichbar machen
# =====================================================================
set -uo pipefail
TARGET=${EES_DIR:-/opt/email-einfach-sicher}
CRON_FILE=/etc/cron.d/email-einfach-sicher-backup
export DEBIAN_FRONTEND=noninteractive

die() { echo "FEHLER: $*" >&2; exit 1; }
need_install() { [ -f "$TARGET/.env" ] || die "email. einfach. sicher. ist auf diesem Server nicht installiert."; cd "$TARGET" || die "Verzeichnis $TARGET nicht erreichbar."; }
[ "$(id -u)" -eq 0 ] || die "Bitte mit sudo starten."

env_get() { grep -E "^$1=" "$TARGET/.env" 2>/dev/null | tail -n1 | cut -d= -f2-; }
env_set() {
  local key=$1 val=$2 f="$TARGET/.env"
  if grep -qE "^$key=" "$f"; then
    sed -i "s|^$key=.*|$key=$val|" "$f"
  else
    echo "$key=$val" >> "$f"
  fi
}
http_port()  { local p; p=$(env_get EES_HTTP_PORT);  echo "${p:-80}"; }
https_port() { local p; p=$(env_get EES_HTTPS_PORT); echo "${p:-443}"; }

valid_port() { [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -ge 1 ] && [ "$1" -le 65535 ]; }

# Lauscht ein Programm auf dem TCP-Port? (ss, sonst /proc/net/tcp)
port_listening() {
  if command -v ss >/dev/null 2>&1; then ss -Hltn "sport = :$1" 2>/dev/null | grep -q .; return; fi
  local hex; hex=$(printf '%04X' "$1")
  awk -v h="$hex" '$4=="0A" { n=split($2,a,":"); if (a[n]==h) f=1 } END { exit !f }' $(ls /proc/net/tcp /proc/net/tcp6 2>/dev/null)
}

# Gibt das Programm aus, das den TCP-Port belegt (leer = frei)
port_user() {
  local who=""
  port_listening "$1" || return 0
  if command -v ss >/dev/null 2>&1; then
    who=$(ss -Hltnp "sport = :$1" 2>/dev/null | grep -oE 'users:\(\("[^"]+' | head -n1 | cut -d'"' -f2)
  fi
  echo "${who:-unbekannt}"
}

# Port frei oder bereits von dieser Anwendung belegt?
port_state() {
  local port=$1 own=$2 who
  who=$(port_user "$port")
  if [ -z "$who" ]; then echo "free"
  elif [ "$own" = 1 ] && is_running && [[ "$who" == docker* ]]; then echo "own"
  else echo "used:$who"
  fi
}

is_running() {
  [ -f "$TARGET/docker-compose.yml" ] || return 1
  (cd "$TARGET" && docker compose ps --status running --services 2>/dev/null | grep -qx app)
}

health_wait() {
  for _ in $(seq 1 60); do
    if docker compose exec -T app python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)" >/dev/null 2>&1; then
      echo "Die Anwendung läuft."; return 0
    fi
    sleep 2
  done
  echo "WARNUNG: Die Anwendung antwortet nicht. Bitte Protokoll prüfen." >&2
  return 1
}

cli() { docker compose exec -T app python -m ees.cli "$@"; }

cmd_info() {
  echo "manage_version=2"
  . /etc/os-release 2>/dev/null
  echo "os=${PRETTY_NAME:-unbekannt}"
  echo "os_id=${ID:-}"
  echo "hostname=$(hostname)"
  echo "ram_mb=$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo)"
  local dir=/opt; [ -d "$TARGET" ] && dir=$TARGET
  echo "disk_total_gb=$(df -BG --output=size "$dir" | tail -n1 | tr -dc 0-9)"
  echo "disk_free_gb=$(df -BG --output=avail "$dir" | tail -n1 | tr -dc 0-9)"
  echo "ips=$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.' | head -3 | tr '\n' ' ' | sed 's/ $//')"
  echo "ssh_port=$(ss -Hltnp 2>/dev/null | grep -m1 -E '"sshd' | awk '{print $4}' | sed 's/.*://')"
  if command -v docker >/dev/null 2>&1; then echo "docker=1"; else echo "docker=0"; fi
  if [ ! -f "$TARGET/.env" ]; then
    echo "installed=0"
    echo "port_80=$(port_state 80 0)"
    echo "port_443=$(port_state 443 0)"
    return 0
  fi
  cd "$TARGET" || exit 1
  echo "installed=1"
  echo "version=$(cat VERSION 2>/dev/null || echo unbekannt)"
  echo "http_port=$(http_port)"
  echo "https_port=$(https_port)"
  echo "clamav=$(env_get EES_CLAMAV)"
  echo "setup_code=$(env_get EES_SETUP_CODE)"
  if is_running; then echo "running=1"; else echo "running=0"; fi
  echo "services=$(docker compose ps --status running --services 2>/dev/null | tr '\n' ' ' | sed 's/ $//')"
  if [ -f "$CRON_FILE" ]; then
    echo "autobackup=1"
    echo "autobackup_time=$(awk '!/^#/ && NF {printf "%02d:%02d", $2, $1; exit}' "$CRON_FILE")"
    if grep -q -- '--config-only' "$CRON_FILE"; then echo "autobackup_mode=config"; else echo "autobackup_mode=full"; fi
  else
    echo "autobackup=0"
  fi
  if [ -f /etc/apt/apt.conf.d/20auto-upgrades ] && grep -q 'Unattended-Upgrade "1"' /etc/apt/apt.conf.d/20auto-upgrades \
     && dpkg -s unattended-upgrades >/dev/null 2>&1; then echo "autoupdates=1"; else echo "autoupdates=0"; fi
  if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then echo "firewall=1"; else echo "firewall=0"; fi
  echo "backups_count=$(find backups -maxdepth 1 -name 'sicherung-*.tar.gz' 2>/dev/null | wc -l)"
  echo "data_gb=$(du -s --block-size=1G data 2>/dev/null | cut -f1)"
  if is_running; then
    cli info 2>/dev/null | grep -E '^[a-z_]+=' || true
  fi
}

cmd_portcheck() {
  valid_port "${1:-}" && valid_port "${2:-}" || die "Ungültige Ports."
  [ "$1" != "$2" ] || die "HTTP- und HTTPS-Port müssen verschieden sein."
  local own=0 p
  [ -f "$TARGET/.env" ] && own=1
  for p in "$1" "$2"; do
    if [ "$own" = 1 ] && { [ "$p" = "$(http_port)" ] || [ "$p" = "$(https_port)" ]; }; then
      echo "port_$p=$(port_state "$p" 1)"
    else
      echo "port_$p=$(port_state "$p" 0)"
    fi
  done
}

firewall_open() {
  command -v ufw >/dev/null 2>&1 || return 0
  ufw status 2>/dev/null | grep -q "Status: active" || return 0
  ufw allow "$1/tcp" >/dev/null
  ufw allow "$2/tcp" >/dev/null
  ufw allow "$2/udp" >/dev/null
}
firewall_close() {
  command -v ufw >/dev/null 2>&1 || return 0
  ufw status 2>/dev/null | grep -q "Status: active" || return 0
  ufw delete allow "$1/tcp" >/dev/null 2>&1 || true
  ufw delete allow "$2/tcp" >/dev/null 2>&1 || true
  ufw delete allow "$2/udp" >/dev/null 2>&1 || true
}

cmd_ports() {
  need_install
  local new_http=${1:-} new_https=${2:-} old_http old_https
  valid_port "$new_http" && valid_port "$new_https" || die "Ungültige Ports."
  [ "$new_http" != "$new_https" ] || die "HTTP- und HTTPS-Port müssen verschieden sein."
  old_http=$(http_port); old_https=$(https_port)
  if [ "$new_http" = "$old_http" ] && [ "$new_https" = "$old_https" ]; then
    echo "Ports unverändert ($new_http/$new_https)."; return 0
  fi
  local p st
  for p in "$new_http" "$new_https"; do
    [ "$p" = "$old_http" ] || [ "$p" = "$old_https" ] && continue
    st=$(port_state "$p" 0)
    [ "$st" = free ] || die "Port $p ist bereits belegt (${st#used:})."
  done
  echo "Ändere Ports: HTTP $old_http → $new_http, HTTPS $old_https → $new_https"
  env_set EES_HTTP_PORT "$new_http"
  env_set EES_HTTPS_PORT "$new_https"
  firewall_open "$new_http" "$new_https"
  docker compose up -d --remove-orphans || die "Neustart fehlgeschlagen."
  health_wait
  cli ports-changed "$old_https" "$new_https" || true
  [ "$old_http" != "$new_http" ] || [ "$old_https" != "$new_https" ] && firewall_close "$old_http" "$old_https"
  firewall_open "$new_http" "$new_https"
  echo "Ports geändert."
}

cmd_clamav() {
  need_install
  case "${1:-}" in
    on)
      local mem; mem=$(awk '/MemTotal/ {print $2}' /proc/meminfo)
      [ "$mem" -ge 2500000 ] || echo "WARNUNG: Nur $((mem/1024)) MB Arbeitsspeicher – ClamAV benötigt ca. 2 GB."
      env_set EES_CLAMAV 1; env_set COMPOSE_PROFILES clamav
      echo "Lade und starte den Virenscanner (das kann einige Minuten dauern) ..."
      docker compose up -d --remove-orphans || die "Start fehlgeschlagen." ;;
    off)
      env_set EES_CLAMAV 0; env_set COMPOSE_PROFILES ""
      docker compose stop clamav >/dev/null 2>&1 || true
      docker compose rm -f clamav >/dev/null 2>&1 || true
      docker compose up -d --remove-orphans || die "Neustart fehlgeschlagen." ;;
    *) die "on oder off angeben." ;;
  esac
  health_wait
  echo "Virenscanner: ${1}"
}

cmd_autobackup() {
  need_install
  case "${1:-}" in
    on)
      local t=${2:-02:30} mode=${3:-config} h m opt="--config-only" what="Konfiguration"
      [[ "$t" =~ ^([01][0-9]|2[0-3]):([0-5][0-9])$ ]] || die "Uhrzeit im Format HH:MM angeben."
      [ "$mode" = full ] && { opt=""; what="Vollsicherung inkl. Dateien"; }
      h=$((10#${t%%:*})); m=$((10#${t##*:}))
      cat > "$CRON_FILE" <<CRON
# email. einfach. sicher. – tägliche Sicherung (verwaltet vom Installationsprogramm)
$m $h * * * root bash $TARGET/backup.sh $opt >> $TARGET/backups/backup.log 2>&1
CRON
      chmod 644 "$CRON_FILE"
      echo "Tägliche Sicherung ($what) um $t Uhr eingeschaltet, Aufbewahrung 7 Tage, in $TARGET/backups." ;;
    off) rm -f "$CRON_FILE"; echo "Tägliche Sicherung ausgeschaltet." ;;
    *) die "on oder off angeben." ;;
  esac
}

cmd_autoupdates() {
  case "${1:-}" in
    on)
      apt-get -o DPkg::Lock::Timeout=900 update -qq && apt-get -o DPkg::Lock::Timeout=900 install -y -qq unattended-upgrades >/dev/null || die "Installation fehlgeschlagen."
      cat > /etc/apt/apt.conf.d/20auto-upgrades <<'APT'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT
      echo "Automatische Sicherheitsupdates eingeschaltet." ;;
    off)
      cat > /etc/apt/apt.conf.d/20auto-upgrades <<'APT'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "0";
APT
      echo "Automatische Sicherheitsupdates ausgeschaltet." ;;
    *) die "on oder off angeben." ;;
  esac
}

cmd_firewall() {
  case "${1:-}" in
    on)
      command -v ufw >/dev/null 2>&1 || { apt-get -o DPkg::Lock::Timeout=900 update -qq && apt-get -o DPkg::Lock::Timeout=900 install -y -qq ufw >/dev/null; } || die "ufw konnte nicht installiert werden."
      local ssh_ports
      ssh_ports=$(ss -Hltnp 2>/dev/null | grep sshd | awk '{print $4}' | sed 's/.*://' | sort -u)
      [ -n "$ssh_ports" ] || ssh_ports=22
      for p in $ssh_ports; do ufw allow "$p/tcp" >/dev/null; echo "SSH-Port $p freigegeben."; done
      if [ -f "$TARGET/.env" ]; then
        ufw allow "$(http_port)/tcp" >/dev/null; ufw allow "$(https_port)/tcp" >/dev/null; ufw allow "$(https_port)/udp" >/dev/null
        echo "Ports $(http_port) und $(https_port) freigegeben."
      fi
      ufw --force enable >/dev/null
      echo "Firewall eingeschaltet."
      echo "Hinweis: Docker-Ports werden von Docker selbst freigegeben; die Firewall schützt alle übrigen Dienste." ;;
    off) command -v ufw >/dev/null 2>&1 && ufw --force disable >/dev/null; echo "Firewall ausgeschaltet." ;;
    *) die "on oder off angeben." ;;
  esac
}

cmd_list_backups() {
  need_install
  find backups -maxdepth 1 -type f \( -name 'sicherung-*.tar.gz' -o -name 'upload-*.tar.gz' \) -printf '%f\t%s\t%TY-%Tm-%Td %TH:%TM\n' 2>/dev/null | sort -r
}

safe_backup_name() {
  local f
  f=$(basename -- "${1:-}")
  [[ "$f" =~ ^[A-Za-z0-9._-]+\.tar\.gz$ ]] || die "Ungültiger Dateiname."
  [ -f "$TARGET/backups/$f" ] || die "Sicherung $f nicht gefunden."
  echo "$TARGET/backups/$f"
}

cmd_restore() {
  need_install
  local file; file=$(safe_backup_name "${1:-}") || exit 1
  echo "Prüfe Sicherung $(basename "$file") ..."
  local list; list=$(tar -tzf "$file" 2>/dev/null) || die "Datei ist keine gültige Sicherung (tar.gz)."
  echo "$list" | grep -qx '.env' || echo "$list" | grep -qx './.env' || die "Die Sicherung enthält keine .env – keine gültige Sicherung?"
  echo "$list" | grep -q 'data/ees-backup.db' || die "Die Sicherung enthält keine Datenbank."
  if echo "$list" | grep -qE '(^/|(^|/)\.\.(/|$))' || echo "$list" | grep -vqE '^(\./)?(\.env|VERSION|caddy(/.*)?|data(/.*)?)$'; then
    die "Die Sicherung enthält unerwartete Dateien – Wiederherstellung abgebrochen."
  fi
  if tar -tvzf "$file" | grep -qE '^[lhbcp]'; then
    die "Die Sicherung enthält Verknüpfungen oder Gerätedateien – Wiederherstellung abgebrochen."
  fi
  local tmp; tmp=$(mktemp -d "$TARGET/restore.XXXXXX")
  tar --no-same-owner --no-same-permissions -xzf "$file" -C "$tmp" || { rm -rf "$tmp"; die "Entpacken fehlgeschlagen."; }

  echo "Erstelle Sicherheitskopie des aktuellen Stands ..."
  bash "$TARGET/backup.sh" --config-only || echo "WARNUNG: Sicherheitskopie fehlgeschlagen."

  echo "Stoppe die Anwendung ..."
  docker compose stop app >/dev/null 2>&1 || true

  local stamp; stamp=$(date +%Y%m%d-%H%M%S)
  # vorherige Reste früherer Wiederherstellungen entfernen, aktuellen Stand beiseitelegen
  rm -rf "$TARGET"/data.vor-wiederherstellung-*
  mv data "data.vor-wiederherstellung-$stamp"
  mv "$tmp/data" data
  if [ ! -d data/files ] && [ -d "data.vor-wiederherstellung-$stamp/files" ]; then
    # Konfigurationssicherung: vorhandene Dateien behalten
    mv "data.vor-wiederherstellung-$stamp/files" data/files
  fi
  mv data/ees-backup.db data/ees.db
  rm -f data/ees.db-wal data/ees.db-shm

  # .env: Schlüssel aus der Sicherung, serverbezogene Einstellungen (Ports, ClamAV) von diesem Server
  cp .env ".env.vor-wiederherstellung-$stamp"; chmod 600 ".env.vor-wiederherstellung-$stamp"
  local keep_http keep_https keep_clam keep_prof old_https
  keep_http=$(http_port); keep_https=$(https_port)
  old_https=$(grep -E '^EES_HTTPS_PORT=' "$tmp/.env" | tail -n1 | cut -d= -f2-); old_https=${old_https:-443}
  keep_clam=$(env_get EES_CLAMAV); keep_prof=$(env_get COMPOSE_PROFILES)
  # nur bekannte Einträge übernehmen (keine fremden Docker-Compose-Variablen aus einer Datei von außen)
  local k v
  for k in EES_SECRET_KEY EES_SETUP_CODE TZ; do
    v=$(grep -E "^$k=" "$tmp/.env" | tail -n1 | cut -d= -f2-)
    [ -n "$v" ] || continue
    [[ "$v" =~ ^[A-Za-z0-9+/=_.:-]+$ ]] || die "Ungültiger Wert für $k in der Sicherung."
    env_set "$k" "$v"
  done
  [ -n "$(env_get EES_SECRET_KEY)" ] || die "Kein Hauptschlüssel in der Sicherung."
  env_set EES_HTTP_PORT "$keep_http"; env_set EES_HTTPS_PORT "$keep_https"
  env_set EES_CLAMAV "${keep_clam:-0}"; env_set COMPOSE_PROFILES "$keep_prof"
  if [ -d "$tmp/caddy" ]; then rm -rf caddy; mv "$tmp/caddy" caddy; fi
  rm -rf "$tmp"
  mkdir -p data/files data/uploads caddy
  chown -R 1000:1000 data caddy
  chmod 750 data

  echo "Starte die Anwendung ..."
  docker compose up -d --remove-orphans || die "Start fehlgeschlagen."
  health_wait || true
  cli ports-changed "$old_https" "$keep_https" >/dev/null 2>&1 || true
  echo "Wiederherstellung abgeschlossen."
  echo "Der vorherige Stand liegt in $TARGET/data.vor-wiederherstellung-$stamp und .env.vor-wiederherstellung-$stamp"
  echo "(kann gelöscht werden, wenn alles funktioniert)."
}

cmd="${1:-}"; shift || true
case "$cmd" in
  info) cmd_info ;;
  portcheck) cmd_portcheck "$@" ;;
  ports) cmd_ports "$@" ;;
  clamav) cmd_clamav "$@" ;;
  autobackup) cmd_autobackup "$@" ;;
  autoupdates) cmd_autoupdates "$@" ;;
  firewall) cmd_firewall "$@" ;;
  backup) need_install; bash "$TARGET/backup.sh" "$@" ;;
  list-backups) cmd_list_backups ;;
  delete-backup) need_install; f=$(safe_backup_name "${1:-}") || exit 1; rm -f -- "$f"; echo "Gelöscht: $(basename "$f")" ;;
  restore) cmd_restore "$@" ;;
  logs) need_install; docker compose logs --no-color --tail "${1:-200}" 2>&1 ;;
  restart) need_install; docker compose restart && health_wait ;;
  users) need_install; cli list-users ;;
  ip-access) need_install; cli ip-access "${1:-}" ;;
  reset-2fa|reset-link|unlock) need_install; cli "$cmd" "${1:-}" ;;
  *) sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
