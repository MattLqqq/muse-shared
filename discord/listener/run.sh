#!/bin/bash
# Start/stop/status/ensure for the dual Discord listeners:
# gateway_listener.py (Gateway, primary) + rest_poller.py (REST
# gap-filling). Each runs detached (setsid) with its own pidfile.
DIR="$(cd "$(dirname "$0")" && pwd)"

# is_running <pidfile> <script-basename>
# Verify cmdline too: a reused PID must not pass as a listener.
# Boundary match so e.g. rest_poller.py never matches a cmdline that
# merely contains it as a substring, pid numeric and owned by us.
# The rest_poller check additionally excludes any cmdline mentioning
# gateway_listener.py, so a gateway process can never be mistaken
# for the poller (or vice versa).
is_running() {
  pidfile="$1"; script="$2"
  [ -f "$pidfile" ] || return 1
  pid=$(cat "$pidfile" 2>/dev/null)
  case "$pid" in (*[!0-9]*|'') return 1;; esac
  kill -0 "$pid" 2>/dev/null || return 1
  [ "$(stat -c %u "/proc/$pid" 2>/dev/null || echo -1)" = "$(id -u)" ] \
    || return 1
  cmdline=$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null) || return 1
  printf '%s' "$cmdline" \
    | grep -Eq "(^|[[:space:]/])${script}([[:space:]]|\$)" || return 1
  if [ "$script" = "rest_poller\\.py" ]; then
    case "$cmdline" in (*gateway_listener.py*) return 1;; esac
  fi
  return 0
}

# start_one <name> <script.py> ; pidfile/out derive from <name>
start_one() {
  name="$1"; script="$2"
  pidfile="$DIR/$name.pid"
  if is_running "$pidfile" "${script%.py}\\.py"; then
    echo "$name already running pid $(cat "$pidfile")"
    return 0
  fi
  setsid nohup python3 "$DIR/$script" >> "$DIR/$name.out" 2>&1 < /dev/null &
  echo $! > "$pidfile"
  echo "$name started pid $!"
}

stop_one() {
  name="$1"; script="$2"
  pidfile="$DIR/$name.pid"
  if is_running "$pidfile" "${script%.py}\\.py"; then
    kill "$(cat "$pidfile")"
    echo "$name stopped"
  else
    echo "$name not running"
  fi
  rm -f "$pidfile"
}

status_one() {
  name="$1"; script="$2"
  pidfile="$DIR/$name.pid"
  if is_running "$pidfile" "${script%.py}\\.py"; then
    echo "$name running pid $(cat "$pidfile")"
    return 0
  fi
  echo "$name not running"
  return 1
}

case "${1:-}" in
  start|ensure)
    # ensure (watchdog): start whichever of the two is down.
    start_one gateway_listener gateway_listener.py
    start_one rest_poller rest_poller.py
    ;;
  stop)
    stop_one gateway_listener gateway_listener.py
    stop_one rest_poller rest_poller.py
    ;;
  status)
    rc=0
    status_one gateway_listener gateway_listener.py || rc=1
    status_one rest_poller rest_poller.py || rc=1
    exit $rc
    ;;
  *)
    echo "usage: $0 {start|stop|status|ensure}"; exit 2
    ;;
esac
