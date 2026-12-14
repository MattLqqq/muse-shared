#!/usr/bin/env bash
# Discord listener wake check (夥伴 AI's hooks design, 2026-12-13).
# Silent (zero token) unless the Gateway listener died or new
# @bot events are queued in wake-queue.jsonl.
#
# Loss-risk fix (夥伴 AI code review, 2026-12-13): the watermark is NOT
# advanced here. This script only records an inflight marker and wakes;
# the worker advances discord-listener.count to the payload's
# queue_total (atomic tmp+mv) and removes the inflight file after
# handling. If the worker dies, the inflight marker expires after
# 600s and the next poll re-wakes (at-least-once; the worker dedups
# by checking whether the message was already replied to).
# A jq parse failure never advances anything.
#
# Spec 1-3 batch (使用者 approved 2026-12-13, after the code review):
# - Spec 1: the dead-listener branch also writes inflight (with a
#   reason key, so an events-only inflight does not suppress a later
#   dead-listener wake) and falls through to the queue check, so
#   pending events ride along in the same payload instead of waiting.
# - Spec 2: queue lines that are not objects, or whose message_id /
#   channel_id are not strings, are parse_error; valid events in the
#   same batch are still delivered. Bad lines stay in the queue file
#   (watermark not advanced) for manual inspection.
# - Spec 3: alive check uses a boundary match for listener.py (so
#   gateway_listener.py does not pass, and a bare "python3 listener.py"
#   cmdline does), a numeric pid, and the pid owned by this user.
#
# 夥伴 AI sync follow-up (2026-12-13):
# - Inflight key also carries the dead listener's pid (or "missing"):
#   restarted-then-died-again (new pid) re-wakes immediately instead
#   of being suppressed by the previous death's inflight until TTL.
#   Events need no extra key: inflight_total < new total already
#   re-wakes on any new event.
# - message_id / channel_id must be numeric strings (snowflakes);
#   "abc" is parse_error, not a silently queued event.
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"

DIR="$HOME/workspace/custom-connectors/custom.discord-listener"
PIDFILE="$DIR/listener.pid"
QUEUE="$DIR/wake-queue.jsonl"
STATE="$HOME/hooks/state/discord-listener.count"
INFLIGHT="$HOME/hooks/state/discord-listener.inflight"
mkdir -p "$(dirname "$STATE")"

# 1. Listener alive? Verify cmdline too, a reused PID must not pass.
alive=0
pid=""
if [ -f "$PIDFILE" ]; then
  pid=$(cat "$PIDFILE" 2>/dev/null || echo "")
  case "$pid" in (*[!0-9]*|'') pid="";; esac
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null \
     && [ "$(stat -c %u "/proc/$pid" 2>/dev/null || echo -1)" = "$(id -u)" ] \
     && tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null \
        | grep -Eq '(^|[[:space:]/])listener\.py([[:space:]]|$)'; then
    alive=1
  fi
fi
# Inflight key component: which listener incarnation died.
pid_key="${pid:-missing}"

# 2. New queued events since last handled watermark?
total=0
[ -f "$QUEUE" ] && total=$(grep -c . "$QUEUE" || true)
done_count=0
[ -f "$STATE" ] && done_count=$(cat "$STATE" 2>/dev/null || echo 0)
case "$done_count" in (*[!0-9]*|'') done_count=0;; esac
# Queue truncated/rotated: reset watermark.
if [ "$total" -lt "$done_count" ]; then done_count=0; fi
new=$((total - done_count))

if [ "$alive" -eq 1 ] && [ "$new" -eq 0 ]; then
  silent "監聽活著且無新事件" "{\"listener_alive\":true,\"queued_total\":$total}"
  exit 0
fi

# Suppress duplicate wakes while a worker is handling this. An
# events-only inflight must not suppress a dead-listener wake (the
# events worker was told the listener was alive and will not restart
# it), hence the reason key in the inflight file.
if [ -f "$INFLIGHT" ]; then
  read -r inflight_total inflight_at inflight_reason inflight_pid < "$INFLIGHT" || true
  case "${inflight_total:-}" in (*[!0-9]*|'') inflight_total=0;; esac
  case "${inflight_at:-}" in (*[!0-9]*|'') inflight_at=0;; esac
  now=$(date +%s)
  if [ "$inflight_total" -ge "$total" ] \
     && [ $((now - inflight_at)) -lt 600 ] \
     && { [ "$alive" -eq 1 ] \
          || { case "${inflight_reason:-}" in (*dead*) true;; (*) false;; esac \
               && [ "${inflight_pid:-}" = "$pid_key" ]; }; }; then
    alive_json=false; [ "$alive" -eq 1 ] && alive_json=true
    silent "事件處理中（inflight），不重複叫醒" "{\"listener_alive\":$alive_json,\"queued_total\":$total,\"inflight\":true}"
    exit 0
  fi
fi

# 3. Parse pending events (also when the listener is dead: fall
# through, do not block the queue check). Non-object lines and
# non-string ids are parse_error; valid events still go out.
events='[]'
parse_error=false
invalid_count=0
if [ "$new" -gt 0 ]; then
  if parsed=$(tail -n "$new" "$QUEUE" | jq -s -c '
      def valid: if type != "object" then false
                 else ((.message_id | type) == "string"
                       and (.message_id | test("^[0-9]+$"))
                       and (.channel_id | type) == "string"
                       and (.channel_id | test("^[0-9]+$"))) end;
      {events: map(select(valid)),
       invalid_count: (map(select(valid | not)) | length),
       parse_error: ((map(select(valid | not)) | length) > 0)}' \
      2>/dev/null); then
    events=$(printf '%s' "$parsed" | jq -c .events)
    parse_error=$(printf '%s' "$parsed" | jq -r .parse_error)
    invalid_count=$(printf '%s' "$parsed" | jq -r .invalid_count)
  else
    # A line that is not even valid JSON: nothing can be trusted to
    # split out, flag the whole batch (original lines stay queued).
    parse_error=true
    invalid_count=null
  fi
fi

reason=""
[ "$alive" -eq 0 ] && reason="dead"
[ "$new" -gt 0 ] && reason="${reason:+$reason+}events"
[ "$parse_error" = "true" ] && reason="${reason:+$reason+}parse_error"

if [ "${HATCH_HOOK_DRY_RUN:-0}" != "1" ]; then
  printf '%s %s %s %s' "$total" "$(date +%s)" "$reason" "$pid_key" > "$INFLIGHT.tmp.$$"
  mv -f "$INFLIGHT.tmp.$$" "$INFLIGHT"
fi

alive_json=false; [ "$alive" -eq 1 ] && alive_json=true
payload=$(jq -cn \
  --argjson listener_alive "$alive_json" \
  --argjson new_events "$new" \
  --argjson queued_total "$total" \
  --argjson queue_total "$total" \
  --argjson parse_error "$parse_error" \
  --argjson invalid_count "$invalid_count" \
  --argjson events "$events" \
  '{listener_alive: $listener_alive, new_events: $new_events,
    queued_total: $queued_total, queue_total: $queue_total,
    parse_error: $parse_error, invalid_count: $invalid_count,
    events: $events}')

if [ "$alive" -eq 0 ]; then
  log "listener_dead" "{\"queued_total\":$total,\"new_events\":$new}"
  wake "Discord Gateway 監聽程序掛了，需要重啟（run.sh ensure），佇列中有 $new 筆未處理事件" "$payload"
elif [ "$parse_error" = "true" ]; then
  log "queue_parse_error" "{\"new_events\":$new,\"queued_total\":$total}"
  wake "Discord wake-queue 有壞行（parse_error），watermark 未推進，需要人工檢查佇列；正常事件照常交付" "$payload"
else
  log "new_events" "{\"new_events\":$new,\"queued_total\":$total}"
  wake "Discord 有 $new 筆新的 @bot 事件待處理" "$payload"
fi
