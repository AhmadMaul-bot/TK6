#!/usr/bin/env bash
set -euo pipefail

# Konfigurasi firewall UFW untuk perangkat kasir POS UMKM pada jaringan LAN
PORT="${POS_PORT:-8765}"
LAN_SUBNET="${POS_LAN_SUBNET:-192.168.1.0/24}"

RULES=(
  "ufw default deny incoming"
  "ufw default allow outgoing"
  "ufw allow from ${LAN_SUBNET} to any port ${PORT} proto tcp comment 'Akses POS UMKM LAN'"
  "ufw --force enable"
)

if [[ "${1:-}" == "--dry-run" ]]; then
  printf '%s\n' '[DRY-RUN] Rencana aturan firewall POS UMKM (ufw):'
  for cmd in "${RULES[@]}"; do
    printf '  + %s\n' "$cmd"
  done
  exit 0
fi

for cmd in "${RULES[@]}"; do
  eval "sudo $cmd"
done
sudo ufw status verbose
