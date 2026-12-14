#!/bin/bash
# Start/stop/status for the Discord Gateway listener.
DIR="$(cd "$(dirname "$0")" && pwd)"
PIDFILE="$DIR/listener.pid"

is_running() {
  # Verify cmdline too: a reused PID must not pass as the listener.
  # Boundary match (Spec 3, 2026-12-13): gateway_listener.py must not
  # pass, a bare "python3 listener.py" cmdline must; pid numeric and
  # owned by this user.
  [ -f "$PIDFILE" ] || return 1
  pid=$(cat "$PIDFILE" 2>/dev/null)
  case "$pid" in (*[!0-9]*|'') return 1;; esac
  kill -0 "$pid" 2>/dev/null \
    && [ "$(stat -c %u "/proc/$pid" 2>/dev/null || echo -1)" = "$(id -u)" ] \
    && tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null \
       | grep -Eq '(^|[[:space:]/])listener\.py([[:space:]]|$)'
}

case "$1" in
  start)
    if is_running; then echo "already running pid $(cat "$PIDFILE")"; exit 0; fi
    setsid nohup python3 "$DIR/listener.py" >> "$DIR/listener.out" 2>&1 < /dev/null &
    echo $! > "$PIDFILE"
    echo "started pid $!"
    ;;
  stop)
    if is_running; then kill "$(cat "$PIDFILE")"; echo "stopped"; else echo "not running"; fi
    rm -f "$PIDFILE"
    ;;
  status)
    if is_running; then echo "running pid $(cat "$PIDFILE")"; else echo "not running"; exit 1; fi
    ;;
  ensure)
    # For watchdog: start only if not running.
    if is_running; then echo "running pid $(cat "$PIDFILE")"; else "$0" start; fi
    ;;
  *)
    echo "usage: $0 {start|stop|status|ensure}"; exit 2
    ;;
esac
