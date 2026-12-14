#!/usr/bin/env bash
# Discord dual-listener watchdog (runs every 15s via hook).
#
# Silent (zero token) while both listeners (gateway_listener.py +
# rest_poller.py) are alive and no unhandled wake events are queued.
# Wakes the agent when either listener died, when wake-queue.jsonl
# holds events with message_id > woken_watermark, or when the queue
# contains malformed lines (parse_error, delivered in the same batch
# as any valid events).
#
# State lives in ONE file, listener/state.json, keys split by writer:
#   poll_watermark   rest_poller only
#   woken_watermark  the agent, after handling (snowflake string)
#   inflight         {"key": ..., "ts": epoch} -- this script writes
#                    it when waking; the agent clears it after
#                    handling. Watermarks are snowflake strings
#                    compared as strings (length, then lexicographic),
#                    NEVER queue line counts.
#
# Loss-risk discipline: this script never advances woken_watermark.
# It only records inflight and wakes; the agent advances the
# watermark and clears inflight after handling. If the agent dies,
# inflight expires after 600s and the next poll re-wakes
# (at-least-once; the agent dedups by message_id). The inflight key
# covers reason + dead pids + pending count/max id, so a new event,
# a newly dead listener, or a restart-then-die-again (new pid) all
# re-wake immediately instead of being suppressed.
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"

# Listener dir: env override, else ../listener relative to this
# script (repo layout), else the installed connector location.
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -n "${DISCORD_LISTENER_DIR:-}" ]; then
  DIR="$DISCORD_LISTENER_DIR"
elif [ -f "$SCRIPT_DIR/../listener/discord_common.py" ]; then
  DIR="$(cd "$SCRIPT_DIR/../listener" && pwd)"
else
  DIR="$HOME/workspace/custom-connectors/custom.discord-listener"
fi
QUEUE="$DIR/wake-queue.jsonl"
STATE_JSON="$DIR/state.json"

# alive <pidfile> <script-regex> [exclude-substring]
# pid numeric + owned by this user + cmdline boundary match, so a
# reused pid or a lookalike script name cannot pass. The rest_poller
# check excludes gateway_listener.py from the cmdline outright.
alive() {
  pidfile="$1"; pattern="$2"; exclude="${3:-}"
  pid=""
  [ -f "$pidfile" ] && pid=$(cat "$pidfile" 2>/dev/null || echo "")
  case "$pid" in (*[!0-9]*|'') echo "0 missing"; return;; esac
  if kill -0 "$pid" 2>/dev/null \
     && [ "$(stat -c %u "/proc/$pid" 2>/dev/null || echo -1)" = "$(id -u)" ]; then
    cmdline=$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || echo "")
    if printf '%s' "$cmdline" \
         | grep -Eq "(^|[[:space:]/])${pattern}([[:space:]]|\$)"; then
      if [ -z "$exclude" ] || [ "${cmdline#*"$exclude"}" = "$cmdline" ]; then
        echo "1 $pid"
        return
      fi
    fi
  fi
  echo "0 $pid"
}

read -r gateway_alive gateway_pid \
  <<< "$(alive "$DIR/gateway_listener.pid" 'gateway_listener\.py')"
read -r rest_alive rest_pid \
  <<< "$(alive "$DIR/rest_poller.pid" 'rest_poller\.py' 'gateway_listener.py')"

# Read woken_watermark + inflight from state.json (tolerant: a
# missing/corrupt file reads as watermark "0", no inflight).
state_fields=$(python3 - "$STATE_JSON" <<'PYEOF' 2>/dev/null || echo '0  0'
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        state = json.load(fh)
    if not isinstance(state, dict):
        state = {}
except Exception:
    state = {}
woken = state.get("woken_watermark")
woken = woken if isinstance(woken, str) and woken.isdigit() else "0"
inflight = state.get("inflight") or {}
key = inflight.get("key") if isinstance(inflight, dict) else None
ts = inflight.get("ts") if isinstance(inflight, dict) else None
print(woken, key if isinstance(key, str) and key else "-",
      ts if isinstance(ts, (int, float)) else 0)
PYEOF
)
read -r woken_watermark inflight_key inflight_ts <<< "$state_fields"
case "$woken_watermark" in (*[!0-9]*|'') woken_watermark=0;; esac
case "$inflight_ts" in (*[!0-9]*|'') inflight_ts=0;; esac

# Scan the queue: valid events with id > woken_watermark (snowflake
# string compare in jq), malformed lines flagged parse_error in the
# same batch. A line is malformed when it is not JSON, not an object,
# or message_id/channel_id are not numeric strings.
scan='{"events":[],"invalid_count":0,"parse_error":false,"max_message_id":null}'
if [ -f "$QUEUE" ]; then
  scan=$(jq -R -s -c --arg woken "$woken_watermark" '
    def snow_gt(a; b): (a | length) > (b | length)
                        or ((a | length) == (b | length) and a > b);
    def valid: if type != "object" then false
               else ((.message_id | type) == "string"
                     and (.message_id | test("^[0-9]+$"))
                     and (.channel_id | type) == "string"
                     and (.channel_id | test("^[0-9]+$"))) end;
    [split("\n")[] | select(length > 0)
     | (try fromjson catch null)] as $lines
    | {events: [$lines[] | select(valid)
                | select(snow_gt(.message_id; $woken))],
       invalid_count: ([$lines[] | select(valid | not)] | length),
       parse_error: (([$lines[] | select(valid | not)] | length) > 0)}
    | .max_message_id = (if (.events | length) == 0 then null
                         else (.events | map(.message_id)
                               | sort_by([length, .]) | last) end)
  ' "$QUEUE")
fi
events=$(printf '%s' "$scan" | jq -c .events)
new_events=$(printf '%s' "$scan" | jq -r '.events | length')
parse_error=$(printf '%s' "$scan" | jq -r .parse_error)
invalid_count=$(printf '%s' "$scan" | jq -r .invalid_count)
max_message_id=$(printf '%s' "$scan" | jq -r '.max_message_id // "none"')

reason=""
[ "$gateway_alive" -eq 0 ] && reason="dead_gateway"
[ "$rest_alive" -eq 0 ] && reason="${reason:+$reason+}dead_rest_poller"
[ "$new_events" -gt 0 ] && reason="${reason:+$reason+}events"
[ "$parse_error" = "true" ] && reason="${reason:+$reason+}parse_error"

gateway_json=false; [ "$gateway_alive" -eq 1 ] && gateway_json=true
rest_json=false; [ "$rest_alive" -eq 1 ] && rest_json=true
both_json=false
[ "$gateway_alive" -eq 1 ] && [ "$rest_alive" -eq 1 ] && both_json=true

if [ -z "$reason" ]; then
  silent "雙監聽活著且無新事件" \
    "{\"gateway_alive\":true,\"rest_poller_alive\":true,\"listener_alive\":true,\"new_events\":0}"
  exit 0
fi

# Suppress duplicate wakes while an agent handles this exact batch.
key="${reason}|gw=${gateway_pid}|rest=${rest_pid}|n=${new_events}|max=${max_message_id}|bad=${invalid_count}"
now=$(date +%s)
if [ "$inflight_key" = "$key" ] && [ $((now - inflight_ts)) -lt 600 ]; then
  silent "事件處理中（inflight），不重複叫醒" \
    "{\"gateway_alive\":$gateway_json,\"rest_poller_alive\":$rest_json,\"listener_alive\":$both_json,\"new_events\":$new_events,\"inflight\":true}"
  exit 0
fi

if [ "${HATCH_HOOK_DRY_RUN:-0}" != "1" ]; then
  # Merge inflight into state.json under the same flock discipline as
  # discord_common.update_state, preserving other writers keys.
  python3 - "$STATE_JSON" "$key" "$now" <<'PYEOF'
import fcntl, json, os, sys
state_path, key, ts = sys.argv[1], sys.argv[2], int(sys.argv[3])
os.makedirs(os.path.dirname(os.path.abspath(state_path)), exist_ok=True)
with open(state_path + ".lock", "a+", encoding="utf-8") as lock_fh:
    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
    try:
        try:
            with open(state_path, encoding="utf-8") as fh:
                state = json.load(fh)
            if not isinstance(state, dict):
                state = {}
        except Exception:
            state = {}
        state["inflight"] = {"key": key, "ts": ts}
        tmp = f"{state_path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, state_path)
    finally:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
PYEOF
fi

payload=$(jq -cn \
  --argjson gateway_alive "$gateway_json" \
  --argjson rest_poller_alive "$rest_json" \
  --argjson listener_alive "$both_json" \
  --argjson new_events "$new_events" \
  --argjson parse_error "$parse_error" \
  --argjson invalid_count "$invalid_count" \
  --arg woken_watermark "$woken_watermark" \
  --arg max_message_id "$max_message_id" \
  --arg reason "$reason" \
  --argjson events "$events" \
  '{gateway_alive: $gateway_alive,
    rest_poller_alive: $rest_poller_alive,
    listener_alive: $listener_alive,
    new_events: $new_events, parse_error: $parse_error,
    invalid_count: $invalid_count,
    woken_watermark: $woken_watermark,
    max_message_id: (if $max_message_id == "none" then null
                     else $max_message_id end),
    reason: $reason, events: $events}')

log "discord_watchdog" \
  "{\"reason\":\"$reason\",\"new_events\":$new_events}"
if [ "$gateway_alive" -eq 0 ] || [ "$rest_alive" -eq 0 ]; then
  wake "Discord 監聽程序有掛掉的（$reason），需要 run.sh ensure 重啟；佇列中有 $new_events 筆未處理事件" "$payload"
elif [ "$parse_error" = "true" ]; then
  wake "Discord wake-queue 有壞行（parse_error），woken_watermark 未推進，需要檢查佇列；正常事件照常交付" "$payload"
else
  wake "Discord 有 $new_events 筆新的 @bot 事件待處理" "$payload"
fi
