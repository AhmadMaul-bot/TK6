#!/usr/bin/env bash
set -euo pipefail

export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-/home/padli/.Xauthority}"

BASE_DIR="/home/padli/TK-6D"
BUKTI_DIR="$BASE_DIR/bukti"
SYNC_DIR="$(mktemp -d /tmp/tk6d_sync.XXXXXX)"

cleanup() {
  rm -rf "$SYNC_DIR"
}
trap cleanup EXIT

gnome-terminal --title="TK6D_DEMO_TERM" --geometry=114x35 -- \
  bash -c "cd '$BASE_DIR' && bash artefak/demo_pos_linux.sh --gnome-pause '$SYNC_DIR'" &

capture_stage() {
  local num="$1"
  local out_png="$2"
  local target="$BUKTI_DIR/$out_png"

  for _ in $(seq 1 150); do
    [[ -f "$SYNC_DIR/ready_${num}" ]] && break
    sleep 0.2
  done
  if [[ ! -f "$SYNC_DIR/ready_${num}" ]]; then
    echo "Timeout menunggu ready_${num}" >&2
    exit 1
  fi

  local win_id=""
  for _ in $(seq 1 30); do
    win_id="$(wmctrl -l | awk '/TK6D_DEMO_TERM/{print $1; exit}')"
    [[ -n "$win_id" ]] && break
    sleep 0.2
  done
  if [[ -n "$win_id" ]]; then
    wmctrl -i -a "$win_id" || true
  fi
  sleep 0.6

  gnome-screenshot -w -f "$target"
  if [[ ! -s "$target" ]]; then
    echo "Gagal mengambil screenshot $target" >&2
    exit 1
  fi
  touch "$SYNC_DIR/done_${num}"
}

capture_stage 1 "ss_01_arsitektur.png"
capture_stage 2 "ss_02_pos_transaksi.png"
capture_stage 3 "ss_04_sumber_daya.png"
capture_stage 4 "ss_05_keamanan_backup.png"

sleep 0.8
ls -lh "$BUKTI_DIR"/*.png "$BUKTI_DIR/hasil-demo.txt"
