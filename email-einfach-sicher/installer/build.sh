#!/usr/bin/env bash
# Baut das grafische Installationsprogramm für Windows, macOS und Linux.
# Voraussetzung: Go >= 1.24.  Aufruf:  bash installer/build.sh
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
VERSION=$(cat "$ROOT/VERSION")
OUT="${OUT:-$ROOT/dist}"
mkdir -p "$HERE/payload" "$OUT"

# Programmpaket (das, was auf dem Server installiert wird)
STAGE=$(mktemp -d)
mkdir "$STAGE/email-einfach-sicher"
for item in app clamav docker-compose.yml install.sh update.sh backup.sh manage.sh VERSION ANLEITUNG.md README.md; do
  cp -a "$ROOT/$item" "$STAGE/email-einfach-sicher/"
done
find "$STAGE" \( -name __pycache__ -o -name .pytest_cache -o -name '*.pyc' -o -name node_modules \) -prune -exec rm -rf {} +
chmod 755 "$STAGE"/email-einfach-sicher/*.sh
tar --owner=0 --group=0 --sort=name -czf "$HERE/payload/paket.tar.gz" -C "$STAGE" email-einfach-sicher
rm -rf "$STAGE"

cd "$HERE"
export CGO_ENABLED=0 GOTOOLCHAIN=${GOTOOLCHAIN:-auto}
LDF="-s -w"
build() { echo "  $3"; GOOS=$1 GOARCH=$2 go build -trimpath -ldflags "$LDF" -o "$OUT/$3" .; }
echo "Baue Installationsprogramm $VERSION ..."
build windows amd64 "email-einfach-sicher-installer-windows.exe"
build darwin  arm64 "email-einfach-sicher-installer-mac-apple-silicon"
build darwin  amd64 "email-einfach-sicher-installer-mac-intel"
build linux   amd64 "email-einfach-sicher-installer-linux"
echo "Fertig: $OUT"
