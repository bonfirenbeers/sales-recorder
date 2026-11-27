#!/usr/bin/env python3
"""
Sales Recorder - a fully offline, self-contained sales recording app.

Uses only the Python standard library (no installs, no internet).
Serves the web interface on http://localhost:8000 and stores every
sale in sales.csv next to this file.

Run:  python3 server.py
"""

import csv
import json
import os
import threading
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", "8000"))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(BASE_DIR, "sales.csv")
INDEX_PATH = os.path.join(BASE_DIR, "index.html")

ITEMS = [
    "Earings",
    "House Decor Item",
    "Chess board",
    "Domino Set",
    "Book Marks",
    "Book Reading Holders",
    "Bowl",
    "Coasters",
]

STATIC_FILES = {
    "/manifest.json": "application/manifest+json",
    "/sw.js": "text/javascript; charset=utf-8",
    "/icons/apple-touch-icon.png": "image/png",
    "/icons/icon-192.png": "image/png",
    "/icons/icon-512.png": "image/png",
}

FIELDS = ["id", "date", "item", "quantity", "unit_price", "total", "recorded_at"]
LOCK = threading.Lock()


def ensure_csv():
    if not os.path.exists(CSV_PATH):
        with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writeheader()


def read_sales():
    ensure_csv()
    with open(CSV_PATH, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        try:
            r["quantity"] = int(r["quantity"])
            r["unit_price"] = float(r["unit_price"])
            r["total"] = float(r["total"])
        except (ValueError, KeyError, TypeError):
            pass
    return rows


def write_sales(rows):
    tmp = CSV_PATH + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            r = dict(r)
            for k in ("unit_price", "total"):
                try:
                    r[k] = f"{float(r[k]):.2f}"
                except (ValueError, KeyError, TypeError):
                    pass
            w.writerow(r)
    os.replace(tmp, CSV_PATH)


def validate(payload):
    item = str(payload.get("item", "")).strip()
    if item not in ITEMS:
        raise ValueError("Please choose an item from the list.")
    try:
        qty = int(payload.get("quantity"))
    except (TypeError, ValueError):
        raise ValueError("Quantity must be a whole number.")
    if qty <= 0:
        raise ValueError("Quantity must be at least 1.")
    try:
        price = round(float(payload.get("unit_price")), 2)
    except (TypeError, ValueError):
        raise ValueError("Unit price must be a number.")
    if price < 0:
        raise ValueError("Unit price cannot be negative.")
    date = str(payload.get("date") or datetime.now().strftime("%Y-%m-%d"))
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        raise ValueError("Date must be in YYYY-MM-DD format.")
    return {
        "id": uuid.uuid4().hex[:10],
        "date": date,
        "item": item,
        "quantity": qty,
        "unit_price": f"{price:.2f}",
        "total": f"{qty * price:.2f}",
        "recorded_at": datetime.now().isoformat(timespec="seconds"),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # keep the terminal quiet

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj))

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            with open(INDEX_PATH, "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif path in STATIC_FILES:
            with open(os.path.join(BASE_DIR, path.lstrip("/")), "rb") as f:
                self._send(200, f.read(), STATIC_FILES[path])
        elif path == "/api/items":
            self._json(200, ITEMS)
        elif path == "/api/sales":
            with LOCK:
                self._json(200, read_sales())
        elif path == "/api/export":
            with LOCK:
                ensure_csv()
                with open(CSV_PATH, "rb") as f:
                    data = f.read()
            self._send(200, data, "text/csv; charset=utf-8",
                       {"Content-Disposition": 'attachment; filename="sales.csv"'})
        else:
            self._json(404, {"error": "Not found"})

    def do_POST(self):
        if self.path != "/api/sales":
            return self._json(404, {"error": "Not found"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            row = validate(payload)
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        except Exception:
            return self._json(400, {"error": "Invalid request."})
        with LOCK:
            rows = read_sales()
            rows.append(row)
            write_sales(rows)
        self._json(201, row)

    def do_DELETE(self):
        prefix = "/api/sales/"
        if not self.path.startswith(prefix):
            return self._json(404, {"error": "Not found"})
        sale_id = self.path[len(prefix):]
        with LOCK:
            rows = read_sales()
            kept = [r for r in rows if r["id"] != sale_id]
            if len(kept) == len(rows):
                return self._json(404, {"error": "Sale not found"})
            write_sales(kept)
        self._json(200, {"deleted": sale_id})


def main():
    ensure_csv()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://localhost:{PORT}"
    print(f"Sales Recorder running at {url}")
    print(f"Data file: {CSV_PATH}")
    print("Press Ctrl+C to stop.")
    if not os.environ.get("NO_BROWSER"):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
