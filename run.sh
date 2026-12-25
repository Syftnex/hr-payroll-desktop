#!/bin/sh
# Local run: builds frontend if needed, serves app+API on loopback only.
set -e
cd "$(dirname "$0")"
[ -d frontend/dist ] || (cd frontend && npm install && npm run build)
mkdir -p data
cd backend
HRPAYROLL_DATABASE_URL="${HRPAYROLL_DATABASE_URL:-sqlite:///../data/hrpayroll.db}" \
HRPAYROLL_DATA_DIR="${HRPAYROLL_DATA_DIR:-../data}" \
.venv/bin/python -m app.main
