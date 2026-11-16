#!/bin/zsh
# Run all ResolveOps services from ONE terminal (in the background), and stop them together.
#
#   scripts/dev.sh up            start mock ADO API (8100), ResolveOps API (8000), ResolveOps UI (8501), mock portal (8502)
#   scripts/dev.sh up phoenix    same, plus Phoenix traces (6006, ~420 MB RAM)
#   scripts/dev.sh status        which services are running
#   scripts/dev.sh logs [name]   follow logs (all, or one: mock-api | api | ui | portal | phoenix); Ctrl-C stops following only
#   scripts/dev.sh down          stop everything this script started
#
# Logs and process ids live in data/run/ (git-ignored). PostgreSQL is started with Homebrew if it is not running.
set -u
ROOT="${0:A:h:h}"
cd "$ROOT" || exit 1
RUN="$ROOT/data/run"
mkdir -p "$RUN"
VENV="$ROOT/.venv/bin"
[ -x /opt/homebrew/bin/brew ] && eval "$(/opt/homebrew/bin/brew shellenv)"
export PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH"

# name | port | health URL | command
SERVICES=(
  "mock-api|8100|http://127.0.0.1:8100/_mock/health|$VENV/uvicorn devops_mock.app:app --host 127.0.0.1 --port 8100"
  "api|8000|http://127.0.0.1:8000/health|$VENV/uvicorn resolveops.api.main:app --host 127.0.0.1 --port 8000"
  "ui|8501|http://127.0.0.1:8501/_stcore/health|$VENV/streamlit run resolveops/ui/app.py --server.port 8501 --server.headless true --browser.gatherUsageStats false"
  "portal|8502|http://127.0.0.1:8502/_stcore/health|$VENV/streamlit run devops_mock/portal/app.py --server.port 8502 --server.headless true --browser.gatherUsageStats false"
)
PHOENIX="phoenix|6006|http://127.0.0.1:6006/|$VENV/phoenix serve"

field() { echo "$1" | cut -d'|' -f"$2"; }
running() { [ -f "$RUN/$1.pid" ] && kill -0 "$(cat "$RUN/$1.pid")" 2>/dev/null; }
port_busy() { lsof -iTCP:"$1" -sTCP:LISTEN -t >/dev/null 2>&1; }

start_one() {
  local name port url cmd
  name=$(field "$1" 1); port=$(field "$1" 2); url=$(field "$1" 3); cmd=$(field "$1" 4)
  if running "$name"; then echo "  $name already running (pid $(cat "$RUN/$name.pid"))"; return; fi
  if port_busy "$port"; then echo "  $name: port $port is already in use by another process - skipped"; return; fi
  nohup ${=cmd} > "$RUN/$name.log" 2>&1 &
  echo $! > "$RUN/$name.pid"
  for _ in {1..60}; do
    if curl -fs -o /dev/null "$url"; then echo "  ✓ $name  http://localhost:$port"; return; fi
    if ! running "$name"; then echo "  ✗ $name exited - see $RUN/$name.log"; tail -5 "$RUN/$name.log"; return; fi
    sleep 1
  done
  echo "  … $name still starting (check: scripts/dev.sh logs $name)"
}

case "${1:-}" in
  up)
    pg_isready -q || { echo "Starting PostgreSQL 17…"; brew services start postgresql@17 >/dev/null; sleep 2; }
    pg_isready -q && echo "  ✓ postgres" || echo "  ✗ postgres not ready"
    for s in "${SERVICES[@]}"; do start_one "$s"; done
    [ "${2:-}" = "phoenix" ] && start_one "$PHOENIX"
    echo "Stop everything with: scripts/dev.sh down"
    ;;
  down)
    for name in phoenix portal ui api mock-api; do
      if running "$name"; then kill "$(cat "$RUN/$name.pid")" 2>/dev/null; echo "  stopped $name"; fi
      rm -f "$RUN/$name.pid"
    done
    ;;
  status)
    for s in "${SERVICES[@]}" "$PHOENIX"; do
      name=$(field "$s" 1); port=$(field "$s" 2)
      if running "$name"; then echo "  ● $name  running  http://localhost:$port  (pid $(cat "$RUN/$name.pid"))"
      elif port_busy "$port"; then echo "  ● $name  running  http://localhost:$port  (started elsewhere - stop it with Ctrl-C in its terminal)"
      else echo "  ○ $name  stopped"; fi
    done
    pg_isready -q && echo "  ● postgres running" || echo "  ○ postgres stopped"
    ;;
  logs)
    if [ -n "${2:-}" ]; then tail -n 30 -f "$RUN/$2.log"; else tail -n 10 -f "$RUN"/*.log; fi
    ;;
  *)
    sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
    ;;
esac
