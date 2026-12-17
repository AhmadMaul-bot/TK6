#!/usr/bin/env python3
"""Aplikasi kasir/POS UMKM ringan berbasis Python 3 stdlib dan SQLite3 (WAL)."""

import argparse
from datetime import datetime, timezone, timedelta
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sqlite3

WIB = timezone(timedelta(hours=7))

SEED_PRODUCTS = [
    ("KOP-01", "Kopi Susu Gula Aren", "Minuman", 18000, 120),
    ("TEH-01", "Teh Tarik Hangat", "Minuman", 12000, 100),
    ("ROT-01", "Roti Bakar Cokelat", "Makanan", 15000, 80),
    ("BRS-05", "Beras Premium 5kg", "Sembako", 72000, 40),
    ("MYK-01", "Minyak Goreng 1L", "Sembako", 18500, 60),
    ("GUL-01", "Gula Pasir 1kg", "Sembako", 17500, 75),
]


def fmt_rp(amount: int) -> str:
    return f"Rp {amount:,}".replace(",", ".")


def get_conn(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(db_path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                price INTEGER NOT NULL,
                stock INTEGER NOT NULL CHECK(stock >= 0)
            );
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                receipt_no TEXT UNIQUE NOT NULL,
                created_at TEXT NOT NULL,
                cashier TEXT NOT NULL,
                payment_method TEXT NOT NULL,
                total_amount INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS transaction_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tx_id INTEGER NOT NULL REFERENCES transactions(id),
                product_id INTEGER NOT NULL REFERENCES products(id),
                qty INTEGER NOT NULL CHECK(qty > 0),
                unit_price INTEGER NOT NULL,
                subtotal INTEGER NOT NULL
            );
            """
        )
        count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if count == 0:
            conn.executemany(
                "INSERT INTO products (sku, name, category, price, stock) VALUES (?, ?, ?, ?, ?)",
                SEED_PRODUCTS,
            )


def process_checkout(db_path: str, payload: dict) -> tuple[int, dict]:
    cashier = str(payload.get("cashier") or "Kasir-1").strip()[:40]
    payment_method = str(payload.get("payment_method") or "Tunai").strip()[:20]
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        return 400, {"error": "Daftar item transaksi tidak boleh kosong."}

    conn = get_conn(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        now_str = datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S WIB")
        seq = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM transactions").fetchone()[0]
        receipt_no = f"POS-{datetime.now(WIB).strftime('%Y%m%d')}-{seq:04d}"

        resolved_items = []
        total_amount = 0
        for entry in items:
            sku = str(entry.get("sku", "")).strip()
            qty = int(entry.get("qty", 0))
            if qty <= 0:
                raise ValueError(f"Jumlah beli untuk {sku} harus > 0.")
            row = conn.execute(
                "SELECT id, sku, name, price, stock FROM products WHERE sku = ?",
                (sku,),
            ).fetchone()
            if row is None:
                raise ValueError(f"SKU tidak ditemukan: {sku}")
            if row["stock"] < qty:
                raise ValueError(
                    f"Stok {row['name']} ({sku}) tidak mencukupi: sisa {row['stock']}, diminta {qty}."
                )
            subtotal = row["price"] * qty
            total_amount += subtotal
            resolved_items.append(
                {
                    "product_id": row["id"],
                    "sku": row["sku"],
                    "name": row["name"],
                    "qty": qty,
                    "unit_price": row["price"],
                    "subtotal": subtotal,
                }
            )

        cur = conn.execute(
            "INSERT INTO transactions (receipt_no, created_at, cashier, payment_method, total_amount) "
            "VALUES (?, ?, ?, ?, ?)",
            (receipt_no, now_str, cashier, payment_method, total_amount),
        )
        tx_id = cur.lastrowid
        for it in resolved_items:
            conn.execute(
                "UPDATE products SET stock = stock - ? WHERE id = ?",
                (it["qty"], it["product_id"]),
            )
            conn.execute(
                "INSERT INTO transaction_items (tx_id, product_id, qty, unit_price, subtotal) "
                "VALUES (?, ?, ?, ?, ?)",
                (tx_id, it["product_id"], it["qty"], it["unit_price"], it["subtotal"]),
            )
        conn.execute("COMMIT;")
        return 201, {
            "receipt_no": receipt_no,
            "created_at": now_str,
            "cashier": cashier,
            "payment_method": payment_method,
            "total_amount": total_amount,
            "items": resolved_items,
        }
    except (ValueError, TypeError, sqlite3.Error) as exc:
        conn.execute("ROLLBACK;")
        return 400, {"error": str(exc)}
    finally:
        conn.close()


def get_summary_data(db_path: str) -> dict:
    with get_conn(db_path) as conn:
        products = [dict(r) for r in conn.execute("SELECT * FROM products ORDER BY id").fetchall()]
        stats = conn.execute(
            "SELECT COUNT(*) AS tx_count, COALESCE(SUM(total_amount), 0) AS revenue FROM transactions"
        ).fetchone()
        total_stock = sum(p["stock"] for p in products)
        recent = [
            dict(r)
            for r in conn.execute(
                "SELECT id, receipt_no, created_at, cashier, payment_method, total_amount "
                "FROM transactions ORDER BY id DESC LIMIT 6"
            ).fetchall()
        ]
        last_receipt = None
        if recent:
            top = recent[0]
            items = [
                dict(r)
                for r in conn.execute(
                    "SELECT p.sku, p.name, ti.qty, ti.unit_price, ti.subtotal "
                    "FROM transaction_items ti JOIN products p ON p.id = ti.product_id "
                    "WHERE ti.tx_id = ?",
                    (top["id"],),
                ).fetchall()
            ]
            last_receipt = {**top, "items": items}
        return {
            "total_transactions": stats["tx_count"],
            "total_revenue": stats["revenue"],
            "total_stock": total_stock,
            "products": products,
            "recent_transactions": recent,
            "last_receipt": last_receipt,
        }


def render_html(db_path: str) -> str:
    data = get_summary_data(db_path)
    prod_rows = "\n".join(
        f"<tr><td><code>{html.escape(p['sku'])}</code></td>"
        f"<td>{html.escape(p['name'])}</td>"
        f"<td>{html.escape(p['category'])}</td>"
        f"<td class='num'>{fmt_rp(p['price'])}</td>"
        f"<td class='num'><b>{p['stock']}</b></td></tr>"
        for p in data["products"]
    )
    tx_rows = "\n".join(
        f"<tr><td><code>{html.escape(t['receipt_no'])}</code></td>"
        f"<td>{html.escape(t['created_at'])}</td>"
        f"<td>{html.escape(t['cashier'])}</td>"
        f"<td><span class='badge'>{html.escape(t['payment_method'])}</span></td>"
        f"<td class='num'>{fmt_rp(t['total_amount'])}</td></tr>"
        for t in data["recent_transactions"]
    ) or "<tr><td colspan='5' style='text-align:center;color:#666'>Belum ada transaksi</td></tr>"

    lr = data["last_receipt"]
    if lr:
        lr_lines = "\n".join(
            f"  {it['name']:<22} x{it['qty']:<2}  {fmt_rp(it['subtotal']):>12}"
            for it in lr["items"]
        )
        receipt_text = (
            f"========================================\n"
            f"   WARUNG DIGITAL KELOMPOK 1 (POS)     \n"
            f"========================================\n"
            f"No Struk : {lr['receipt_no']}\n"
            f"Waktu    : {lr['created_at']}\n"
            f"Kasir    : {lr['cashier']} | {lr['payment_method']}\n"
            f"----------------------------------------\n"
            f"{lr_lines}\n"
            f"----------------------------------------\n"
            f"TOTAL    : {fmt_rp(lr['total_amount'])}\n"
            f"========================================"
        )
    else:
        receipt_text = "Belum ada struk transaksi."

    return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<title>POS Kasir UMKM — Warung Digital Kelompok 1</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ font-family: "Liberation Sans", Arial, sans-serif; margin: 0; background: #f3f5f8; color: #1b2430; }}
  header {{ background: #1f3864; color: #fff; padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; }}
  header h1 {{ margin: 0; font-size: 18px; }}
  .meta {{ font-size: 12px; background: #2f5496; padding: 5px 10px; border-radius: 4px; }}
  main {{ max-width: 1200px; margin: 18px auto; padding: 0 20px; }}
  .cards {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin-bottom: 16px; }}
  .card {{ background: #fff; border: 1px solid #d7dee8; border-radius: 6px; padding: 12px 16px; }}
  .card .lbl {{ font-size: 12px; color: #5c6b7a; text-transform: uppercase; letter-spacing: 0.4px; }}
  .card .val {{ font-size: 22px; font-weight: 700; color: #1f3864; margin-top: 4px; }}
  .grid {{ display: grid; grid-template-columns: 1.45fr 1fr; gap: 16px; }}
  .panel {{ background: #fff; border: 1px solid #d7dee8; border-radius: 6px; padding: 14px 16px; margin-bottom: 16px; }}
  .panel h2 {{ margin: 0 0 10px 0; font-size: 15px; color: #1f3864; border-bottom: 1px solid #e5eaf0; padding-bottom: 6px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ border-bottom: 1px solid #e7ecf2; padding: 7px 6px; text-align: left; }}
  th {{ background: #eef3fa; color: #1f3864; font-weight: 600; }}
  td.num, th.num {{ text-align: right; }}
  .badge {{ background: #d9e2f3; color: #1f3864; padding: 2px 7px; border-radius: 10px; font-size: 11px; font-weight: 600; }}
  pre.struk {{ background: #1c2128; color: #e6edf3; padding: 12px; border-radius: 6px; font-family: "Liberation Mono", monospace; font-size: 12px; line-height: 1.45; margin: 0; }}
</style>
</head>
<body>
<header>
  <h1>POS Kasir UMKM &mdash; Warung Digital Kelompok 1 (Linux Local Node)</h1>
  <div class="meta">Kernel Linux &middot; Python3 + SQLite WAL &middot; PID {os.getpid()}</div>
</header>
<main>
  <div class="cards">
    <div class="card"><div class="lbl">Total Transaksi</div><div class="val">{data['total_transactions']}</div></div>
    <div class="card"><div class="lbl">Total Omzet</div><div class="val">{fmt_rp(data['total_revenue'])}</div></div>
    <div class="card"><div class="lbl">Total Stok Tersedia</div><div class="val">{data['total_stock']} unit</div></div>
  </div>
  <div class="grid">
    <div>
      <div class="panel">
        <h2>Katalog Produk &amp; Stok Real-Time (SQLite3)</h2>
        <table>
          <thead><tr><th>SKU</th><th>Nama Produk</th><th>Kategori</th><th class="num">Harga</th><th class="num">Stok</th></tr></thead>
          <tbody>{prod_rows}</tbody>
        </table>
      </div>
      <div class="panel">
        <h2>Riwayat Transaksi Terbaru</h2>
        <table>
          <thead><tr><th>No. Struk</th><th>Waktu</th><th>Kasir</th><th>Metode</th><th class="num">Total</th></tr></thead>
          <tbody>{tx_rows}</tbody>
        </table>
      </div>
    </div>
    <div>
      <div class="panel">
        <h2>Pratinjau Struk Transaksi Terakhir</h2>
        <pre class="struk">{html.escape(receipt_text)}</pre>
      </div>
    </div>
  </div>
</main>
</body>
</html>"""


class PosHandler(BaseHTTPRequestHandler):
    db_path = ""

    def log_message(self, format, *args):
        pass

    def _send_json(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send_json(200, {"status": "ok", "pid": os.getpid()})
        elif self.path == "/api/products":
            with get_conn(self.db_path) as conn:
                rows = [dict(r) for r in conn.execute("SELECT * FROM products ORDER BY id").fetchall()]
            self._send_json(200, {"products": rows})
        elif self.path == "/api/summary":
            self._send_json(200, get_summary_data(self.db_path))
        elif self.path == "/":
            body = render_html(self.db_path).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self._send_json(404, {"error": "Endpoint tidak ditemukan"})

    def do_POST(self):
        if self.path != "/api/checkout":
            self._send_json(404, {"error": "Endpoint tidak ditemukan"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "Payload JSON tidak valid"})
            return
        status, result = process_checkout(self.db_path, payload)
        self._send_json(status, result)


def main():
    parser = argparse.ArgumentParser(description="POS Kasir UMKM Linux Local Server")
    parser.add_argument("--db", required=True, help="Path berkas SQLite database")
    parser.add_argument("--port", type=int, default=8765, help="Port HTTP lokal (default 8765)")
    args = parser.parse_args()

    init_db(args.db)
    PosHandler.db_path = args.db
    server = ThreadingHTTPServer(("127.0.0.1", args.port), PosHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
