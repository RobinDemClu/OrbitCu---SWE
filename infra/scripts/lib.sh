# Shared functions of daily.sh and backfill.sh (the report, section Deployment). Sourced, not run.
#
# A run is a sequence of independent steps. Each step runs one existing orbitcu CLI command;
# a failing step does not stop the others (their data is still saved), but the run ends with
# a non-zero exit code so that Kubernetes marks the Job Failed and retries it.
#
# Settings: ORBITCU_WORKDIR (/work), ORBITCU_DRY_RUN (1 = print commands only),
# ORBITCU_LOCK_STALE_S (900 s: a lock whose owner stopped refreshing it for this long, e.g. a
# killed pod, is considered abandoned; the owner refreshes it every 60 s),
# ORBITCU_NOTIFY_URL (optional webhook, from the Secret), ORBITCU_NOTIFY_ON (failure|always),
# ORBITCU_TODAY (YYYY-MM-DD, tests only: pretend today is that date).

PARTIAL_MARKERS="SKIPPED|RETRY LATER|could not be downloaded|orbits failed"

declare -a STEP_NAMES=()
declare -A STEP_STATUS=() STEP_RC=() STEP_SECONDS=() STEP_REASON=() STEP_CMD=()
declare -a NOT_AUTOMATED=()
child=0
current_step=""
lock_owned=0
heartbeat_pid=0
finished=0

utc_now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# Every line of the run's output (terminal, kubectl logs, logs/*.log uploaded to storage) goes
# through this filter: the values of the known secrets are replaced by ***. Defence in depth: the
# CLI already avoids printing them (tested, the report, section Deployment), this also covers unexpected errors.
SECRET_VARS="FIRMS_MAP_KEY CDSAPI_KEY ORBITCU_NOTIFY_URL PC_SDK_SUBSCRIPTION_KEY"
redact_stream() {
  SECRET_VARS="$SECRET_VARS" python -u -c '
import os, sys
vals = set()
for name in os.environ["SECRET_VARS"].split():
    v = os.environ.get(name, "")
    if len(v) >= 6:
        vals.add(v)
        vals.update(p for p in v.split(":") if len(p) >= 6)   # "uid:key" style tokens
vals = sorted(vals, key=len, reverse=True)
for line in iter(sys.stdin.readline, ""):
    for v in vals:
        line = line.replace(v, "***")
    sys.stdout.write(line)
    sys.stdout.flush()
'
}

init_run() {  # init_run KIND
  RUN_KIND="$1"
  cd "${ORBITCU_WORKDIR:-/work}"
  mkdir -p logs/runs output cache
  RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)"
  RUN_STARTED="$(utc_now)"
  RUN_START_EPOCH="$(date +%s)"
  LOG="logs/${RUN_KIND}-${RUN_ID}.log"
  STEP_DIR="$(mktemp -d)"
  exec > >(redact_stream | tee -a "$LOG") 2>&1
  trap on_term TERM INT
  trap on_exit EXIT
  TODAY="${ORBITCU_TODAY:-$(date -u +%Y-%m-%d)}"
  date -u -d "$TODAY" > /dev/null 2>&1 || { echo "[$RUN_KIND] invalid ORBITCU_TODAY '$TODAY'"; exit 2; }
  echo "[$RUN_KIND] run $RUN_ID started $RUN_STARTED (date used: $TODAY, dry run: ${ORBITCU_DRY_RUN:-0})"
}

# ---------------------------------------------------------------- lock (one writer on /work)
LOCK_DIR=".orbitcu.lock"

acquire_lock() {
  local stale="${ORBITCU_LOCK_STALE_S:-900}" age owner last
  for _ in 1 2; do
    if mkdir "$LOCK_DIR" 2> /dev/null; then
      printf 'run_id=%s\nkind=%s\nstarted_epoch=%s\nhost=%s\n' "$RUN_ID" "$RUN_KIND" "$RUN_START_EPOCH" "$(hostname)" > "$LOCK_DIR/owner"
      date +%s > "$LOCK_DIR/heartbeat"
      lock_owned=1
      # heartbeat: proves the owner is alive, however long the run takes
      ( while sleep 60; do [ -d "$LOCK_DIR" ] || exit 0; date +%s > "$LOCK_DIR/heartbeat"; done ) &
      heartbeat_pid=$!
      echo "[$RUN_KIND] lock acquired ($LOCK_DIR)"
      return 0
    fi
    owner="$(cat "$LOCK_DIR/owner" 2> /dev/null | tr '\n' ' ')"
    last="$(cat "$LOCK_DIR/heartbeat" 2> /dev/null || sed -n 's/^started_epoch=//p' "$LOCK_DIR/owner" 2> /dev/null)"
    age=$(( $(date +%s) - ${last:-0} ))
    if [ -z "$last" ] || [ "$age" -gt "$stale" ]; then
      echo "[$RUN_KIND] removing an abandoned lock (no heartbeat for ${age}s > ${stale}s): $owner"
      rm -rf "$LOCK_DIR"
      continue
    fi
    echo "[$RUN_KIND] ANOTHER RUN IS ACTIVE on this data (last heartbeat ${age}s ago): $owner"
    echo "[$RUN_KIND] not starting, to avoid two writers on the same files; retry later"
    write_summary "locked" 75
    finished=1
    exit 75
  done
  echo "[$RUN_KIND] could not acquire the lock"; write_summary "locked" 75; finished=1; exit 75
}

release_lock() {
  if [ "$heartbeat_pid" -ne 0 ]; then kill "$heartbeat_pid" 2> /dev/null || true; heartbeat_pid=0; fi
  if [ "$lock_owned" = 1 ] && grep -q "^run_id=$RUN_ID$" "$LOCK_DIR/owner" 2> /dev/null; then
    rm -rf "$LOCK_DIR"; lock_owned=0
  fi
}

# ---------------------------------------------------------------- steps
step() {  # step NAME orbitcu-args...
  local name="$1"; shift
  local out="$STEP_DIR/$name.out" start rc=0
  STEP_NAMES+=("$name"); STEP_CMD[$name]="orbitcu $*"; current_step="$name"
  echo "[$RUN_KIND] $(date -u +%H:%M:%S) step $name: orbitcu $*"
  start="$(date +%s)"
  if [ "${ORBITCU_DRY_RUN:-0}" = "1" ]; then
    : > "$out"
  else
    orbitcu "$@" > "$out" 2>&1 &
    child=$!
    tail -n +1 -f --pid="$child" "$out" &
    local tailpid=$!
    wait "$child" || rc=$?
    child=0
    wait "$tailpid" 2> /dev/null || true
  fi
  STEP_SECONDS[$name]=$(( $(date +%s) - start ))
  STEP_RC[$name]=$rc
  if [ "$rc" -ne 0 ]; then
    STEP_STATUS[$name]="failed"; STEP_REASON[$name]="orbitcu exited with code $rc"
  elif grep -Eq "$PARTIAL_MARKERS" "$out"; then
    STEP_STATUS[$name]="partial"; STEP_REASON[$name]="$(grep -Eo "$PARTIAL_MARKERS" "$out" | sort -u | tr '\n' ',' | sed 's/,$//') reported (exit code 0)"
  else
    STEP_STATUS[$name]="ok"; STEP_REASON[$name]=""
  fi
  current_step=""
  echo "[$RUN_KIND] step $name: ${STEP_STATUS[$name]} in ${STEP_SECONDS[$name]}s ${STEP_REASON[$name]}"
}

not_run() {  # not_run NAME STATUS REASON  (STATUS: failed = should have run; skipped = not due)
  STEP_NAMES+=("$1"); STEP_STATUS[$1]="$2"; STEP_REASON[$1]="$3"; STEP_RC[$1]=""; STEP_SECONDS[$1]=0; STEP_CMD[$1]=""
  echo "[$RUN_KIND] step $1: $2 ($3)"
}

not_automated() {  # documented placeholder: functionality that the daily run cannot do yet
  NOT_AUTOMATED+=("$1")
  echo "[$RUN_KIND] not automated yet: $1"
}

# s5p-batch saves an EMPTY month when no orbit file could be opened, even when the cause is a
# network/authorisation error (fsspec reports every open error as FileNotFoundError, which
# s5p_batch treats as "404, permanent"). A finished month is then never downloaded again.
# Guard: if ALL listed orbits of a month were reported missing and the month file written by
# this run has 0 rows, remove that file so that the next run retries it, and mark the step partial.
s5p_empty_month_guard() {  # s5p_empty_month_guard STEP_NAME
  local name="$1" out="$STEP_DIR/$1.out" m a b f removed=""
  [ -s "$out" ] || return 0
  while read -r m a b; do
    [ "$a" = "$b" ] && [ "$a" -gt 0 ] || continue
    f="output/s5p_batch/$m.parquet"
    [ -f "$f" ] || continue
    [ "$(stat -c %Y "$f")" -ge "$RUN_START_EPOCH" ] || continue
    if python -c "import pyarrow.parquet as pq, sys; sys.exit(0 if pq.read_metadata('$f').num_rows == 0 else 1)" 2> /dev/null; then
      rm -f "$f"; removed="$removed $m"
    fi
  done < <(sed -n 's/.*WARNING \([0-9]\{4\}-[0-9]\{2\}\): \([0-9]*\)\/\([0-9]*\) orbit files listed but missing.*/\1 \2 \3/p' "$out")
  if [ -n "$removed" ]; then
    STEP_STATUS[$name]="partial"
    STEP_REASON[$name]="every orbit file was unreachable for month(s)${removed}; the empty month file(s) were removed so the next run retries them"
    echo "[$RUN_KIND] step $name: GUARD removed empty month file(s)${removed} (all orbits unreachable)"
  fi
}

# ---------------------------------------------------------------- end of run
run_status() {
  local s worst="ok"
  for s in "${STEP_STATUS[@]}"; do
    case "$s" in failed|interrupted) worst="failed";; partial) [ "$worst" = ok ] && worst="partial";; esac
  done
  echo "$worst"
}

write_summary() {  # write_summary STATUS EXIT_CODE
  local status="$1" code="$2" n
  local rows=""
  for n in "${STEP_NAMES[@]}"; do
    rows+="$n"$'\t'"${STEP_STATUS[$n]}"$'\t'"${STEP_RC[$n]}"$'\t'"${STEP_SECONDS[$n]}"$'\t'"${STEP_REASON[$n]}"$'\t'"${STEP_CMD[$n]}"$'\n'
  done
  RUN_ID="$RUN_ID" RUN_KIND="$RUN_KIND" STARTED="$RUN_STARTED" STATUS="$status" CODE="$code" \
  DRY="${ORBITCU_DRY_RUN:-0}" TODAY="$TODAY" LOGFILE="$LOG" ROWS="$rows" \
  NA="$(printf '%s\n' "${NOT_AUTOMATED[@]}")" python - <<'EOF'
import json, os
from datetime import datetime, timezone
steps = []
for line in os.environ["ROWS"].splitlines():
    if not line:
        continue
    name, status, rc, secs, reason, cmd = (line.split("\t") + [""] * 6)[:6]
    steps.append({"name": name, "status": status, "exit_code": int(rc) if rc else None,
                  "seconds": int(secs or 0), "reason": reason, "command": cmd})
s = {"run_id": os.environ["RUN_ID"], "kind": os.environ["RUN_KIND"], "started_utc": os.environ["STARTED"],
     "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "date_used": os.environ["TODAY"],
     "status": os.environ["STATUS"], "exit_code": int(os.environ["CODE"]), "dry_run": os.environ["DRY"] == "1",
     "log": os.environ["LOGFILE"], "steps": steps,
     "not_automated": [x for x in os.environ["NA"].splitlines() if x]}
text = json.dumps(s, indent=1)
for p in (f"logs/runs/{s['kind']}-{s['run_id']}.json", f"logs/last-{s['kind']}.json"):
    tmp = p + ".part"
    open(tmp, "w").write(text + "\n")
    os.replace(tmp, p)
EOF
}

notify() {  # notify STATUS EXIT_CODE  (optional webhook; never fails the run)
  [ -n "${ORBITCU_NOTIFY_URL:-}" ] || return 0
  [ "$1" != "ok" ] || [ "${ORBITCU_NOTIFY_ON:-failure}" = "always" ] || return 0
  local n text="OrbitCu ${RUN_KIND} run ${RUN_ID}: ${1} (exit ${2})."
  for n in "${STEP_NAMES[@]}"; do text+=" ${n}=${STEP_STATUS[$n]}"; done
  TEXT="$text" timeout 20 python - <<'EOF' || echo "[$RUN_KIND] WARNING: notification failed (ignored)"
import json, os, urllib.request
req = urllib.request.Request(os.environ["ORBITCU_NOTIFY_URL"], data=json.dumps({"text": os.environ["TEXT"]}).encode(),
                             headers={"Content-Type": "application/json"}, method="POST")
urllib.request.urlopen(req, timeout=15).read()
EOF
}

finish_run() {
  local status code n
  status="$(run_status)"
  case "$status" in ok) code=0;; partial) code=3;; *) code=1;; esac
  echo "[$RUN_KIND] ---- summary of run $RUN_ID ----"
  for n in "${STEP_NAMES[@]}"; do
    printf '[%s]   %-8s %-12s %5ss  %s\n' "$RUN_KIND" "$n" "${STEP_STATUS[$n]}" "${STEP_SECONDS[$n]}" "${STEP_REASON[$n]}"
  done
  echo "[$RUN_KIND] result: $status (exit code $code)"
  write_summary "$status" "$code"
  notify "$status" "$code"
  finished=1
  exit "$code"
}

on_term() {
  echo "[$RUN_KIND] termination signal received, stopping the current step"
  if [ "$child" -ne 0 ]; then kill -TERM "$child" 2> /dev/null || true; wait "$child" 2> /dev/null || true; fi
  if [ -n "$current_step" ]; then
    STEP_STATUS[$current_step]="interrupted"; STEP_REASON[$current_step]="SIGTERM"
    STEP_RC[$current_step]=143; STEP_SECONDS[$current_step]=0
  fi
  write_summary "interrupted" 143 || true
  notify "interrupted" 143 || true
  finished=1
  exit 143
}

on_exit() {
  release_lock
  rm -rf "$STEP_DIR" 2> /dev/null || true
}
