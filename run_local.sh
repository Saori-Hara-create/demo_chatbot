#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "[1/3] Tạo môi trường ảo Python (.venv)..."
  python3 -m venv .venv
  echo "[2/3] Cài đặt thư viện từ requirements.txt..."
  .venv/bin/pip install -r requirements.txt
fi

echo "[3/3] Khởi chạy tại http://127.0.0.1:8000 (Swagger: http://127.0.0.1:8000/docs)"
.venv/bin/python main.py
