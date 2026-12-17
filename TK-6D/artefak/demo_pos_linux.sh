#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="/home/padli/TK-6D"
ARTEFAK_DIR="$BASE_DIR/artefak"
BUKTI_DIR="$BASE_DIR/bukti"
PORT=8765
CHROME_BIN="/home/padli/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell"

SYNC_DIR=""
if [[ "${1:-}" == "--gnome-pause" ]] && [[ -n "${2:-}" ]]; then
  SYNC_DIR="$2"
fi

mkdir -p "$BUKTI_DIR"
TMPDIR="$(mktemp -d /tmp/tk6d.XXXXXX)"
chmod 700 "$TMPDIR"

POS_PID=""
cleanup() {
  if [[ -n "$POS_PID" ]] && kill -0 "$POS_PID" 2>/dev/null; then
    kill "$POS_PID" 2>/dev/null || true
    wait "$POS_PID" 2>/dev/null || true
  fi
  rm -rf "$TMPDIR"
}
trap cleanup EXIT

stage_start() {
  local num="$1"
  if [[ -n "$SYNC_DIR" ]]; then
    clear
    printf '\033[1;32mpadli@%s\033[0m:\033[1;34m~/TK-6D\033[0m$ bash artefak/demo_pos_linux.sh  # Tahap %s\n' "$(hostname)" "$num"
  fi
}

stage_wait() {
  local num="$1"
  if [[ -n "$SYNC_DIR" ]]; then
    printf '\033[1;32mpadli@%s\033[0m:\033[1;34m~/TK-6D\033[0m$ ' "$(hostname)"
    touch "$SYNC_DIR/ready_${num}"
    for _ in $(seq 1 150); do
      [[ -f "$SYNC_DIR/done_${num}" ]] && return 0
      sleep 0.2
    done
    printf '\n[PERINGATAN] Timeout menunggu konfirmasi screenshot tahap %s\n' "$num" >&2
  fi
}

# ==============================================================================
# TAHAP 1: Arsitektur & Lingkungan Sistem Operasi Linux
# ==============================================================================
stage_start 1
{
  printf '=== TAHAP 1: ARSITEKTUR & LINGKUNGAN LINUX ===\n'
  printf 'Waktu eksekusi : %s\n' "$(date '+%Y-%m-%d %H:%M:%S %Z')"
  printf 'Host praktik   : %s\n' "$(hostname)"
  printf 'Kernel         : %s\n' "$(uname -srmo)"
  grep -E '^(NAME|PRETTY_NAME)=' /etc/os-release
  printf '\n[Spesifikasi CPU]\n'
  lscpu | grep -E '^(Architecture|CPU\(s\)|Model name):'
  printf '\n[Memori & Penyimpanan]\n'
  free -h
  df -Th /
  printf '\n[Runtime & Basis Data]\n'
  printf '%s | SQLite %s\n' "$(python3 --version)" "$(python3 -c 'import sqlite3; print(sqlite3.sqlite_version)')"
  printf '\n[Daftar Artefak]\n'
  ls -lh "$ARTEFAK_DIR" | tail -n +2
} | tee "$BUKTI_DIR/step1_arsitektur.txt"
stage_wait 1

# ==============================================================================
# TAHAP 2: Demonstrasi Aplikasi POS Kasir UMKM & Verifikasi ACID
# ==============================================================================
python3 "$ARTEFAK_DIR/pos_umkm.py" --db "$TMPDIR/pos.db" --port "$PORT" &
POS_PID=$!

for _ in $(seq 1 30); do
  if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${PORT}/health', timeout=1).read()" >/dev/null 2>&1; then
    break
  fi
  sleep 0.2
done
chmod 600 "$TMPDIR/pos.db"

stage_start 2
{
  printf '=== TAHAP 2: DEMONSTRASI APLIKASI POS UMKM (SQLite3 ACID) ===\n'
  printf 'Server POS berjalan pada http://127.0.0.1:%s (PID=%s)\n' "$PORT" "$POS_PID"
  python3 - <<PY
import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:${PORT}"

def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())

_, prods = req("GET", "/api/products")
print("\n[Stok Awal Produk]")
for p in prods["products"]:
    print(f"  {p['sku']} | {p['name']:<22} | Rp {p['price']:>6} | Stok: {p['stock']}")

st1, tx1 = req("POST", "/api/checkout", {
    "cashier": "Padli",
    "payment_method": "Tunai",
    "items": [{"sku": "KOP-01", "qty": 2}, {"sku": "ROT-01", "qty": 1}],
})
print(f"\n[Transaksi #1 - HTTP {st1}] No Struk: {tx1['receipt_no']} | Total: Rp {tx1['total_amount']} | Metode: {tx1['payment_method']}")

st2, tx2 = req("POST", "/api/checkout", {
    "cashier": "Ahmad",
    "payment_method": "QRIS",
    "items": [{"sku": "BRS-05", "qty": 1}, {"sku": "MYK-01", "qty": 2}],
})
print(f"[Transaksi #2 - HTTP {st2}] No Struk: {tx2['receipt_no']} | Total: Rp {tx2['total_amount']} | Metode: {tx2['payment_method']}")

st_err, err = req("POST", "/api/checkout", {
    "cashier": "Padli",
    "payment_method": "Tunai",
    "items": [{"sku": "BRS-05", "qty": 999}],
})
print(f"[Uji Penolakan Stok Kurang - HTTP {st_err}] {err['error']}")

_, summary = req("GET", "/api/summary")
print(f"\n[Ringkasan Setelah 2 Transaksi] Total Tx: {summary['total_transactions']} | Omzet: Rp {summary['total_revenue']} | Sisa Stok Total: {summary['total_stock']} unit")
assert st1 == 201 and st2 == 201 and st_err == 400
PY
} | tee "$BUKTI_DIR/step2_transaksi.txt"

"$CHROME_BIN" --no-sandbox --disable-gpu --disable-dev-shm-usage --window-size=1280,820 \
  --screenshot="$BUKTI_DIR/ss_03_pos_webui.png" "http://127.0.0.1:${PORT}/" >/dev/null 2>&1
stage_wait 2

# ==============================================================================
# TAHAP 3: Manajemen Sumber Daya & Uji Beban Transaksi
# ==============================================================================
stage_start 3
{
  printf '=== TAHAP 3: MANAJEMEN SUMBER DAYA & UJI BEBAN ===\n'
  printf '[Pengukuran Proses Server POS Sebelum Uji Beban]\n'
  ps -o pid,ppid,user,ni,%cpu,%mem,rss,vsz,comm -p "$POS_PID"
  grep -E '^(VmRSS|VmSize|Threads):' "/proc/$POS_PID/status"

  printf '\n[Uji Beban: 50 Transaksi Sekuensial POS]\n'
  python3 - <<PY
import json, time, urllib.request

BASE = "http://127.0.0.1:${PORT}"
t0 = time.perf_counter()
ok = 0
for _ in range(50):
    body = json.dumps({
        "cashier": "Benchmark",
        "payment_method": "QRIS",
        "items": [{"sku": "TEH-01", "qty": 1}],
    }).encode()
    req = urllib.request.Request(BASE + "/api/checkout", data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=5) as resp:
        if resp.status == 201:
            ok += 1
dt = time.perf_counter() - t0
print(f"Transaksi berhasil : {ok}/50")
print(f"Total waktu        : {dt:.3f} detik")
print(f"Throughput         : {ok/dt:.2f} transaksi/detik")
print(f"Latensi rata-rata  : {(dt/ok)*1000:.2f} ms/transaksi")
assert ok == 50
PY

  printf '\n[Pengukuran Proses Server POS Sesudah Uji Beban]\n'
  grep -E '^(VmRSS|VmSize|Threads):' "/proc/$POS_PID/status"
  printf 'Ukuran berkas DB   : %s\n' "$(du -h "$TMPDIR/pos.db" | awk '{print $1}')"

  printf '\n[Kontroler cgroups v2 & Batas systemd]\n'
  cat /sys/fs/cgroup/cgroup.controllers
  grep -E '^(MemoryMax|CPUQuota|TasksMax)=' "$ARTEFAK_DIR/pos-umkm.service"
} | tee "$BUKTI_DIR/step3_sumber_daya.txt"
stage_wait 3

# ==============================================================================
# TAHAP 4: Keamanan SO Linux & Verifikasi Backup Konsisten
# ==============================================================================
stage_start 4
{
  printf '=== TAHAP 4: KEAMANAN SO & BACKUP KONSISTEN ===\n'
  printf '[Pengguna & AppArmor] %s | AppArmor=%s\n' "$(id -un) (uid=$(id -u))" "$(cat /sys/module/apparmor/parameters/enabled 2>/dev/null || echo unknown)"
  printf '[Audit Izin Berkas & Direktori]\n'
  stat -c '%a %A %U:%G %n' "$TMPDIR" "$TMPDIR/pos.db" "$ARTEFAK_DIR/demo_pos_linux.sh" "$ARTEFAK_DIR/pos_umkm.py"
  printf '\n[Hardening systemd Unit]\n'
  grep -E '^(User|NoNewPrivileges|PrivateTmp|ProtectSystem|ProtectHome|ReadWritePaths)=' "$ARTEFAK_DIR/pos-umkm.service"
  printf '\n[Rencana Firewall LAN]\n'
  bash "$ARTEFAK_DIR/firewall-pos.sh" --dry-run

  printf '\n[Backup Konsisten SQLite & Verifikasi Integritas SHA-256]\n'
  python3 - <<PY
import hashlib, sqlite3

src_path = "${TMPDIR}/pos.db"
bak_path = "${TMPDIR}/pos_backup.db"

src = sqlite3.connect(src_path)
dst = sqlite3.connect(bak_path)
with dst:
    src.backup(dst)
src_count = src.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
dst_count = dst.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
src.close()
dst.close()

with open(bak_path, "rb") as f:
    sha = hashlib.sha256(f.read()).hexdigest()

print(f"Jumlah transaksi aktif  : {src_count}")
print(f"Jumlah transaksi backup : {dst_count}")
print(f"SHA-256 berkas backup   : {sha}")
assert src_count == dst_count and src_count == 52
PY
  printf '\nSTATUS: LULUS — semua pengujian arsitektur, POS, sumber daya, dan keamanan terpenuhi.\n'
} | tee "$BUKTI_DIR/step4_keamanan.txt"
stage_wait 4

{
  cat "$BUKTI_DIR/step1_arsitektur.txt"
  printf '\n'
  cat "$BUKTI_DIR/step2_transaksi.txt"
  printf '\n'
  cat "$BUKTI_DIR/step3_sumber_daya.txt"
  printf '\n'
  cat "$BUKTI_DIR/step4_keamanan.txt"
} > "$BUKTI_DIR/hasil-demo.txt"
