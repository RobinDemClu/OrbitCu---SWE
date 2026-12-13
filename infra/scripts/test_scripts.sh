#!/usr/bin/env bash
# Tests of daily.sh / backfill.sh / lib.sh with a fake `orbitcu` command (no network, no key).
# Run inside the OrbitCu image (bash, python, pyarrow):
#   docker run --rm -v "$PWD/infra/scripts:/app/infra/scripts:ro" --entrypoint bash orbitcu:dev /app/infra/scripts/test_scripts.sh
# Used by CI (.github/workflows/ci.yml, job "docker").
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)"
fails=0
pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; fails=$((fails + 1)); }
check() { if eval "$2"; then pass "$1"; else fail "$1"; fi; }

# ---- fake orbitcu: behaviour chosen per command by STUB_<command> (ok|fail|partial|skipped|empty|empty-partial|sleep)
mkdir -p "$T/bin"
cat > "$T/bin/orbitcu" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$STUB_CALLS"
cmd="$1"; var="STUB_${cmd//-/_}"; mode="${!var:-ok}"
end=""; prev=""; for a in "$@"; do [ "$prev" = "--end" ] && end="$a"; prev="$a"; done
case "$mode" in
  ok) echo "stub $cmd: done" ;;
  fail) echo "Traceback (most recent call last): RuntimeError: stub failure"; exit 1 ;;
  partial) echo "3 site-months could not be downloaded (FIRMS quota or network)" ;;
  skipped) echo "SKIPPED $end: APIError: stub" ;;
  empty|empty-partial)
    mkdir -p output/s5p_batch
    python -c "import pandas as pd; pd.DataFrame().to_parquet('output/s5p_batch/$end.parquet')"
    n=52; [ "$mode" = empty-partial ] && n=3
    echo "2026-11-30 04:32:33,690 WARNING $end: $n/52 orbit files listed but missing from storage (404), skipped"
    echo "$end: 0 pixels -> output/s5p_batch/$end.parquet" ;;
  sleep) sleep 60 ;;
  leak) echo "Max retries exceeded with url: /api/area/csv/$FIRMS_MAP_KEY/VIIRS_SNPP_NRT (simulated error)"
        echo "posting to $ORBITCU_NOTIFY_URL failed; token part: ${CDSAPI_KEY#*:}" ;;
esac
EOF
chmod +x "$T/bin/orbitcu"
export PATH="$T/bin:$PATH"

n=0
run() {  # run SCRIPT [args...] with the current environment; sets W (workdir), RC, CALLS, SUM
  n=$((n + 1)); W="$T/w$n"; mkdir -p "$W"
  CALLS="$W/calls.txt"; : > "$CALLS"
  STUB_CALLS="$CALLS" ORBITCU_WORKDIR="$W" bash "$HERE/$1" "${@:2}" > "$W/out.txt" 2>&1
  RC=$?
  SUM="$(ls "$W"/logs/runs/*.json 2> /dev/null | head -1)"
}
status_of() { python -c "import json,sys; s=json.load(open('$SUM')); print({x['name']:x['status'] for x in s['steps']}.get('$1','-'))"; }
field() { python -c "import json; print(json.load(open('$SUM'))['$1'])"; }

export FIRMS_MAP_KEY=dummy CDSAPI_KEY=dummy

echo "== daily.sh"
ORBITCU_DRY_RUN=1 run daily.sh
check "dry run: exit 0, no command executed" '[ $RC -eq 0 ] && [ ! -s "$CALLS" ]'
check "dry run: JSON summary written with status ok and 2 documented placeholders (prices, official statistics)" \
  '[ "$(field status)" = ok ] && [ "$(python -c "import json;print(len(json.load(open(\"$SUM\"))[\"not_automated\"]))")" = 2 ]'

ORBITCU_TODAY=2026-12-02 run daily.sh
check "2 Dec (Wednesday): previous month refreshed first, status map 2025-12..2026-12, exit 0" \
  '[ $RC -eq 0 ] && grep -q "^statusmap --start 2026-11 --end 2026-11 --refresh" "$CALLS" && grep -q "^statusmap --start 2026-01 --end 2026-12" "$CALLS"'
check "2 Dec: s5p-batch on 2026-11..2026-12; image scores not due (weekly, not Monday)" \
  'grep -q "^s5p-batch --start 2026-11 --end 2026-12" "$CALLS" && ! grep -q "^image-scores" "$CALLS" && [ "$(status_of images)" = skipped ]'

check "2 Dec: NOAA-20 heat: 2026-11 refreshed, then 2026-11..2026-12 into its own cache" \
  'grep -q "^statusmap --sensor VIIRS_NOAA20 --start 2026-11 --end 2026-11 --refresh --firms-dir cache/firms_hist_noaa20" "$CALLS" && grep -q "^statusmap --sensor VIIRS_NOAA20 --start 2026-11 --end 2026-12 --firms-dir cache/firms_hist_noaa20" "$CALLS"'
check "2 Dec: published status map = S-NPP 2026-01..2026-10 + NOAA-20 from 2026-11; S-NPP map to /tmp" \
  'grep -q "^statusmap --sensor VIIRS_NOAA20 .*--earlier-dir cache/firms_hist --earlier-from 2026-01 --out output/status_map.html --json output/status_map.json" "$CALLS" && grep -q "^statusmap --start 2026-01 --end 2026-12 --firms-dir cache/firms_hist --out /tmp/status_map_snpp.html" "$CALLS"'
check "2 Dec: NOAA-20 step ok in the summary" '[ "$(status_of firms-noaa20)" = ok ]'
check "2 Dec: ERA5 point series updated from ORBITCU_ERA5_START; SO2 fit not due (weekly)" \
  'grep -q "^era5-update --out output --start 2022-01-01" "$CALLS" && ! grep -q "^so2-copper" "$CALLS" && [ "$(status_of so2)" = skipped ]'

ORBITCU_TODAY=2027-01-04 run daily.sh
check "4 Jan 2027 (Monday): image scores 2026..2027 (previous year still open), refresh of 2026-12" \
  'grep -q "^image-scores --start-year 2026 --end-year 2027" "$CALLS" && grep -q "^statusmap --start 2026-12 --end 2026-12 --refresh" "$CALLS"'

ORBITCU_TODAY=2026-11-30 ORBITCU_SITES="PL-GLOGOW DE-HAMBURG" ORBITCU_IMAGE_SCORES_SENSORS=sentinel2 run daily.sh
check "30 Nov (Monday): no refresh step; image scores 2026 only" \
  '! grep -q -- "--refresh" "$CALLS" && grep -q "^image-scores --start-year 2026 --end-year 2026 --sensors sentinel2 " "$CALLS"'
check "ORBITCU_SITES passed to s5p-batch and image-scores, not to statusmap (which has no --sites)" \
  'grep -q "^s5p-batch .*--sites PL-GLOGOW DE-HAMBURG" "$CALLS" && grep -q "^image-scores .*--sites PL-GLOGOW DE-HAMBURG" "$CALLS" && ! grep -q "^statusmap .*--sites" "$CALLS"'

CDSAPI_KEY= ORBITCU_TODAY=2026-11-11 run daily.sh
check "no CDS key: era5 step failed, the other steps still run, exit 1" \
  '[ $RC -eq 1 ] && [ "$(status_of era5)" = failed ] && ! grep -q "^era5-update" "$CALLS" && grep -q "^s5p-batch" "$CALLS"'

STUB_era5_update=skipped ORBITCU_TODAY=2026-11-11 run daily.sh
check "era5-update reports SKIPPED sites (CDS queue full): step partial, run exit 3" '[ $RC -eq 3 ] && [ "$(status_of era5)" = partial ]'

n=$((n + 1)); W="$T/w$n"; mkdir -p "$W/output/s5p_batch" "$W/output/era5_ts"; : > "$W/output/s5p_batch/2026-11.parquet"; CALLS="$W/calls.txt"; : > "$CALLS"
ORBITCU_TODAY=2026-11-30 STUB_CALLS="$CALLS" ORBITCU_WORKDIR="$W" bash "$HERE/daily.sh" > "$W/out.txt" 2>&1; RC=$?; SUM="$(ls "$W"/logs/runs/*.json | head -1)"
check "30 Nov (Monday) with SO2 pixels and ERA5 wind on disk: SO2 fit runs after era5, step ok" \
  '[ $RC -eq 0 ] && grep -q "^so2-copper --data output --out output/so2_copper" "$CALLS" && [ "$(grep -n "^era5-update" "$CALLS" | cut -d: -f1)" -lt "$(grep -n "^so2-copper" "$CALLS" | cut -d: -f1)" ]'
ORBITCU_TODAY=2026-11-30 run daily.sh
check "30 Nov without SO2 pixels on disk: SO2 step skipped, not failed" '[ "$(status_of so2)" = skipped ] && ! grep -q "^so2-copper" "$CALLS"'

FIRMS_MAP_KEY= ORBITCU_TODAY=2026-11-30 run daily.sh
check "no FIRMS key: firms step failed, s5p and images still run, exit 1" \
  '[ $RC -eq 1 ] && [ "$(status_of firms)" = failed ] && grep -q "^s5p-batch" "$CALLS" && grep -q "^image-scores" "$CALLS"'

ORBITCU_TODAY=2026-11-11 run daily.sh
check "no results folder: index, nowcast, signal and map skipped (not failed), none called, exit 0" \
  '[ $RC -eq 0 ] && [ "$(status_of map)" = skipped ] && [ "$(status_of index)" = skipped ] && [ "$(status_of nowcast)" = skipped ] && [ "$(status_of signal)" = skipped ] && ! grep -Eq "^(sitemap|activity-index|nowcast-china|trading-signal)" "$CALLS"'

n=$((n + 1)); W="$T/w$n"; mkdir -p "$W/results/activity_index"; CALLS="$W/calls.txt"; : > "$CALLS"
ORBITCU_TODAY=2026-11-11 STUB_CALLS="$CALLS" ORBITCU_WORKDIR="$W" bash "$HERE/daily.sh" > "$W/out.txt" 2>&1; RC=$?; SUM="$(ls "$W"/logs/runs/*.json | head -1)"
check "results folder present: results map rebuilt from it into output/, step ok" \
  '[ $RC -eq 0 ] && grep -q "^sitemap --data results --out output/carte_statut_fonderies.html" "$CALLS" && [ "$(status_of map)" = ok ]'
check "results folder present: index, nowcast and signal update it, in that order, before the map" \
  '[ "$(grep -Eo "^(activity-index|nowcast-china|trading-signal|sitemap)" "$CALLS" | tr "\n" " ")" = "activity-index nowcast-china trading-signal sitemap " ] && grep -q "^activity-index --results results --firms-dir cache/firms_hist --firms-dir-noaa20 cache/firms_hist_noaa20 --tcc-dir output/era5_tcc" "$CALLS"'

STUB_statusmap=partial ORBITCU_TODAY=2026-11-11 run daily.sh
check "statusmap reports missing site-months but exits 0: step partial, run exit 3" \
  '[ $RC -eq 3 ] && [ "$(status_of firms)" = partial ] && [ "$(field status)" = partial ]'

STUB_s5p_batch=skipped ORBITCU_TODAY=2026-11-11 run daily.sh
check "s5p-batch prints SKIPPED with exit 0: step partial, run exit 3" '[ $RC -eq 3 ] && [ "$(status_of s5p)" = partial ]'

STUB_s5p_batch=fail ORBITCU_TODAY=2026-11-30 run daily.sh
check "s5p-batch crashes: step failed, image scores still run, exit 1" \
  '[ $RC -eq 1 ] && [ "$(status_of s5p)" = failed ] && grep -q "^image-scores" "$CALLS"'

STUB_s5p_batch=empty ORBITCU_TODAY=2026-11-11 run daily.sh
check "all orbits unreachable: the empty month file is removed (retried next run), step partial" \
  '[ $RC -eq 3 ] && [ ! -e "$W/output/s5p_batch/2026-11.parquet" ] && [ "$(status_of s5p)" = partial ] && grep -q "GUARD removed" "$W/out.txt"'
STUB_s5p_batch=empty-partial ORBITCU_TODAY=2026-11-11 run daily.sh
check "only some orbits missing (3/52, may be real 404s): the month file is kept" \
  '[ -e "$W/output/s5p_batch/2026-11.parquet" ] && [ "$(status_of s5p)" = ok ]'

n=$((n + 1)); W="$T/w$n"; mkdir -p "$W/.orbitcu.lock"; printf 'run_id=OTHER\nkind=backfill\nstarted_epoch=%s\n' "$(date +%s)" > "$W/.orbitcu.lock/owner"
CALLS="$W/calls.txt"; : > "$CALLS"; STUB_CALLS="$CALLS" ORBITCU_WORKDIR="$W" bash "$HERE/daily.sh" > "$W/out.txt" 2>&1; RC=$?; SUM="$(ls "$W"/logs/runs/*.json | head -1)"
check "lock held by an active run: exit 75, nothing executed, lock kept, summary 'locked'" \
  '[ $RC -eq 75 ] && [ ! -s "$CALLS" ] && grep -q run_id=OTHER "$W/.orbitcu.lock/owner" && [ "$(field status)" = locked ]'

n=$((n + 1)); W="$T/w$n"; mkdir -p "$W/.orbitcu.lock"; printf 'run_id=OLD\nkind=backfill\nstarted_epoch=%s\n' "$(( $(date +%s) - 80000 ))" > "$W/.orbitcu.lock/owner"
date +%s > "$W/.orbitcu.lock/heartbeat"
CALLS="$W/calls.txt"; : > "$CALLS"; STUB_CALLS="$CALLS" ORBITCU_WORKDIR="$W" bash "$HERE/daily.sh" > "$W/out.txt" 2>&1; RC=$?
check "long backfill (started 22 h ago) with a fresh heartbeat: still respected, exit 75" '[ $RC -eq 75 ] && [ ! -s "$CALLS" ]'

n=$((n + 1)); W="$T/w$n"; mkdir -p "$W/.orbitcu.lock"; printf 'run_id=OLD\nkind=daily\nstarted_epoch=%s\n' "$(( $(date +%s) - 3000 ))" > "$W/.orbitcu.lock/owner"
echo "$(( $(date +%s) - 1000 ))" > "$W/.orbitcu.lock/heartbeat"
CALLS="$W/calls.txt"; : > "$CALLS"; ORBITCU_TODAY=2026-11-11 STUB_CALLS="$CALLS" ORBITCU_WORKDIR="$W" bash "$HERE/daily.sh" > "$W/out.txt" 2>&1; RC=$?
check "abandoned lock (no heartbeat for 1000 s > 900 s, e.g. killed pod): taken over, run completes, lock released" \
  '[ $RC -eq 0 ] && grep -q "removing an abandoned lock" "$W/out.txt" && [ ! -e "$W/.orbitcu.lock" ]'

n=$((n + 1)); W="$T/w$n"; mkdir -p "$W"; CALLS="$W/calls.txt"; : > "$CALLS"
STUB_statusmap=sleep ORBITCU_TODAY=2026-11-11 STUB_CALLS="$CALLS" ORBITCU_WORKDIR="$W" bash "$HERE/daily.sh" > "$W/out.txt" 2>&1 &
pid=$!; sleep 2; hb1="$(cat "$W/.orbitcu.lock/heartbeat" 2> /dev/null)"; kill -TERM "$pid"; wait "$pid"
check "a running owner writes a heartbeat file in the lock" '[ -n "$hb1" ] && [ "$hb1" -ge $(( $(date +%s) - 120 )) ]'

n=$((n + 1)); W="$T/w$n"; mkdir -p "$W"; CALLS="$W/calls.txt"; : > "$CALLS"
STUB_statusmap=sleep ORBITCU_TODAY=2026-11-11 STUB_CALLS="$CALLS" ORBITCU_WORKDIR="$W" bash "$HERE/daily.sh" > "$W/out.txt" 2>&1 &
pid=$!; sleep 3; kill -TERM "$pid"; wait "$pid"; RC=$?; SUM="$(ls "$W"/logs/runs/*.json | head -1)"
check "SIGTERM during a step: exit 143, step 'interrupted', lock released" \
  '[ $RC -eq 143 ] && [ "$(field status)" = interrupted ] && [ "$(status_of firms)" = interrupted ] && [ ! -e "$W/.orbitcu.lock" ]'

# notification webhook (local receiver)
python - <<'EOF' > "$T/hook.log" 2>&1 &
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        print("POST", body, flush=True); self.send_response(200); self.end_headers()
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", 18080), H).serve_forever()
EOF
hook=$!; sleep 1
STUB_s5p_batch=fail ORBITCU_TODAY=2026-11-11 ORBITCU_NOTIFY_URL=http://127.0.0.1:18080/hook run daily.sh
sleep 1
check "failure notification posted (run id and step statuses, no secret)" \
  'grep -q "POST .*OrbitCu daily run .*: failed (exit 1).*s5p=failed" "$T/hook.log" && ! grep -q dummy "$T/hook.log"'
before="$(grep -c POST "$T/hook.log")"
ORBITCU_TODAY=2026-11-11 ORBITCU_NOTIFY_URL=http://127.0.0.1:18080/hook run daily.sh; sleep 1
check "no notification for a successful run (ORBITCU_NOTIFY_ON=failure by default)" '[ "$(grep -c POST "$T/hook.log")" = "$before" ]'
ORBITCU_TODAY=2026-11-11 ORBITCU_NOTIFY_ON=always ORBITCU_NOTIFY_URL=http://127.0.0.1:1/unreachable run daily.sh
check "unreachable webhook (ORBITCU_NOTIFY_ON=always): warning only, the run result is unchanged (exit 0)" '[ $RC -eq 0 ] && grep -q "notification failed (ignored)" "$W/out.txt"'
kill "$hook" 2> /dev/null

SECRET1=fake0firms0key0for0redaction0test; SECRET2=4242:fake0cds0token0for0redaction; SECRET3=https://chat.example/hook/fake0webhook0token0
FIRMS_MAP_KEY=$SECRET1 CDSAPI_KEY=$SECRET2 ORBITCU_NOTIFY_URL=$SECRET3 ORBITCU_NOTIFY_ON=never STUB_statusmap=leak ORBITCU_TODAY=2026-11-11 run daily.sh
sleep 1
check "a command that prints secrets: values replaced by *** in the output and in logs/daily-*.log" \
  'grep -q "csv/\*\*\*/VIIRS" "$W/out.txt" && ! grep -rqE "fake0firms0key|fake0cds0token|fake0webhook0token" "$W/out.txt" "$W/logs" \
   && grep -q "token part: \*\*\*" "$W"/logs/daily-*.log'
check "redaction keeps the run working: same status and summary as without it" '[ $RC -eq 0 ] && [ "$(field status)" = ok ]'

echo "== backfill.sh"
run backfill.sh s5p 2026-13 2026-10
check "invalid month refused (exit 2), nothing executed" '[ $RC -eq 2 ] && [ ! -s "$CALLS" ]'
run backfill.sh s5p 2026-10 2026-01
check "start after end refused (exit 2)" '[ $RC -eq 2 ]'
ORBITCU_SITES=PL-GLOGOW run backfill.sh s5p 2022-01 2026-10
check "s5p backfill: one s5p-batch call over the range, with sites, exit 0" \
  '[ $RC -eq 0 ] && [ "$(cat "$CALLS")" = "s5p-batch --start 2022-01 --end 2026-10 --out output --workers 4 --sites PL-GLOGOW" ]'
run backfill.sh firms 2019-01 2026-10
check "firms backfill: map written to /tmp, not over the daily status map" \
  'grep -q "^statusmap --start 2019-01 --end 2026-10 --firms-dir cache/firms_hist --out /tmp/backfill_status_map.html" "$CALLS"'
run backfill.sh images 2018 2025
check "images backfill: image-scores 2018..2025" 'grep -q "^image-scores --start-year 2018 --end-year 2025" "$CALLS"'
n=$((n + 1)); W="$T/w$n"; mkdir -p "$W/.orbitcu.lock"; printf 'run_id=DAILY\nkind=daily\nstarted_epoch=%s\n' "$(date +%s)" > "$W/.orbitcu.lock/owner"
CALLS="$W/calls.txt"; : > "$CALLS"; STUB_CALLS="$CALLS" ORBITCU_WORKDIR="$W" bash "$HERE/backfill.sh" s5p 2022-01 2022-02 > "$W/out.txt" 2>&1; RC=$?
check "backfill while the daily run holds the lock: exit 75, nothing executed" '[ $RC -eq 75 ] && [ ! -s "$CALLS" ]'

rm -rf "$T"
echo
if [ "$fails" -ne 0 ]; then echo "Script tests: $fails check(s) FAILED"; exit 1; fi
echo "Script tests: all checks passed"
