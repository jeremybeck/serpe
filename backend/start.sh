#!/bin/bash

set -u

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND_DIR="$PROJECT_ROOT/backend"
FRONTEND_DIR="$PROJECT_ROOT/frontend"
API_URL="http://localhost:5050"
FRONTEND_URL="http://localhost:3000"
API_PID=""
REACT_PID=""
MPLCONFIGDIR="${MPLCONFIGDIR:-${TMPDIR:-/tmp}/serpe-matplotlib}"
SERPE_FLASK_DEBUG="${SERPE_FLASK_DEBUG:-0}"
SERPE_DATA_SOURCE="${SERPE_DATA_SOURCE:-postgis}"
SERPE_ENABLE_PARQUET_FALLBACK="${SERPE_ENABLE_PARQUET_FALLBACK:-false}"
DATABASE_URL="${DATABASE_URL:-postgresql://serpe:serpe_dev_password@localhost:5432/serpe}"

kill_tree() {
    local pid="$1"
    local child

    if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then
        return 0
    fi

    for child in $(pgrep -P "$pid" 2>/dev/null); do
        kill_tree "$child"
    done

    kill "$pid" 2>/dev/null
}

cleanup() {
    echo ""
    echo "Shutting down servers..."

    kill_tree "$REACT_PID"
    kill_tree "$API_PID"

    wait "$REACT_PID" 2>/dev/null
    wait "$API_PID" 2>/dev/null
}

shutdown() {
    cleanup
    exit 0
}

wait_for_api() {
    echo "Waiting for API at $API_URL..."

    for _ in $(seq 1 120); do
        if ! kill -0 "$API_PID" 2>/dev/null; then
            echo "API server exited before it became ready."
            wait "$API_PID"
            exit $?
        fi

        STATUS_JSON="$(curl -fsS "$API_URL/api/status" 2>/dev/null)"
        if [ -n "$STATUS_JSON" ]; then
            if [ "$SERPE_DATA_SOURCE" != "postgis" ]; then
                return 0
            fi

            if printf '%s' "$STATUS_JSON" | grep -q '"available":true'; then
                return 0
            fi
        fi

        sleep 1
    done

    echo "API server did not become ready within 120 seconds."
    cleanup
    exit 1
}

check_backend_dependencies() {
    if python - <<'PY' >/dev/null 2>&1
import flask
import sqlalchemy
import psycopg
PY
    then
        return 0
    fi

    echo "Backend Python dependencies are missing."
    echo "Install them with:"
    echo "  cd \"$BACKEND_DIR\" && python -m pip install -r requirements.txt"
    exit 1
}

trap shutdown SIGINT SIGTERM

echo "Starting Serpe API server..."
mkdir -p "$MPLCONFIGDIR"
export MPLCONFIGDIR
export SERPE_FLASK_DEBUG
export SERPE_DATA_SOURCE
export SERPE_ENABLE_PARQUET_FALLBACK
export DATABASE_URL
cd "$BACKEND_DIR" || exit 1
check_backend_dependencies
python -u api/main.py &
API_PID=$!

wait_for_api

echo "Starting React development server..."
cd "$FRONTEND_DIR" || exit 1
npm run dev &
REACT_PID=$!

echo ""
echo "Services started."
echo "API: $API_URL"
echo "Frontend: $FRONTEND_URL"
echo ""
echo "Press Ctrl+C to stop both services."

while true; do
    if ! kill -0 "$API_PID" 2>/dev/null; then
        wait "$API_PID"
        STATUS=$?
        echo "API server exited with status $STATUS."
        cleanup
        exit "$STATUS"
    fi

    if ! kill -0 "$REACT_PID" 2>/dev/null; then
        wait "$REACT_PID"
        STATUS=$?
        echo "React development server exited with status $STATUS."
        cleanup
        exit "$STATUS"
    fi

    sleep 1
done
