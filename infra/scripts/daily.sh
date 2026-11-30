#!/usr/bin/env bash
# OrbitCu daily pipeline, run by the CronJob orbitcu-daily (docs/OPERATIONS.md).
# Calls only existing orbitcu CLI commands, one after the other (they share /work and the
# CLI has no locking). Every step is incremental: finished months/years already on disk
# are skipped by the CLI itself, so a retry or a re-run is cheap and safe.
#
# Settings (ConfigMap orbitcu-config): ORBITCU_WORKDIR, ORBITCU_STATUSMAP_MONTHS,
# ORBITCU_FIRMS_WORKERS, ORBITCU_S5P_WORKERS, ORBITCU_IMAGE_SCORES_WORKERS,
# ORBITCU_RUN_IMAGE_SCORES (daily|weekly|never), ORBITCU_DRY_RUN (1 = print, run nothing).
# Keys (Secret orbitcu-credentials): FIRMS_MAP_KEY, CDSAPI_KEY.
set -Eeuo pipefail

cd "${ORBITCU_WORKDIR:-/work}"
mkdir -p logs output cache
RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)"
LOG="logs/daily-${RUN_ID}.log"
exec > >(tee -a "$LOG") 2>&1

child=0
on_term() {
  echo "[daily] termination signal received, stopping current step"
  if [ "$child" -ne 0 ]; then kill -TERM "$child" 2>/dev/null || true; wait "$child" || true; fi
  exit 143
}
trap on_term TERM INT

run() {
  echo "[daily] $(date -u +%H:%M:%S) + orbitcu $*"
  if [ "${ORBITCU_DRY_RUN:-0}" = "1" ]; then return 0; fi
  orbitcu "$@" &
  child=$!
  local rc=0
  wait "$child" || rc=$?
  child=0
  return "$rc"
}

month_start="$(date -u +%Y-%m-01)"
cur="$(date -u +%Y-%m)"
prev="$(date -u -d "${month_start} -1 month" +%Y-%m)"
first="$(date -u -d "${month_start} -$(( ${ORBITCU_STATUSMAP_MONTHS:-12} - 1 )) month" +%Y-%m)"
day="$(date -u +%-d)"
dow="$(date -u +%u)"   # 1 = Monday
year="$(date -u +%Y)"
fw="${ORBITCU_FIRMS_WORKERS:-4}"

echo "[daily] run ${RUN_ID}: current month ${cur}, previous ${prev}, dry run ${ORBITCU_DRY_RUN:-0}"

# 1. VIIRS (FIRMS). statusmap never refreshes a past month once cached, so early in a
#    month re-download the previous month to pick up its last hours.
if [ "$day" -le 5 ]; then
  run statusmap --start "$prev" --end "$prev" --refresh --firms-dir cache/firms_hist \
      --out /tmp/refresh_status_map.html --workers "$fw"
fi
run statusmap --start "$first" --end "$cur" --firms-dir cache/firms_hist \
    --out output/status_map.html --json output/status_map.json --workers "$fw"

# 2. Sentinel-5P SO2 (unfinished months are redone, finished ones skipped)
run s5p-batch --start "$prev" --end "$cur" --out output --workers "${ORBITCU_S5P_WORKERS:-4}"

# 3. Sentinel-2 / Landsat heat scores: each call rescores the whole current year (costly)
case "${ORBITCU_RUN_IMAGE_SCORES:-weekly}" in
  daily) do_img=1 ;;
  weekly) [ "$dow" = "1" ] && do_img=1 || do_img=0 ;;
  *) do_img=0 ;;
esac
if [ "$do_img" = "1" ]; then
  start_year="$year"
  [ "$(date -u +%m)" = "01" ] && start_year=$(( year - 1 ))   # previous year is open until 31 Jan
  run image-scores --start-year "$start_year" --end-year "$year" --out output/image_scores \
      --workers "${ORBITCU_IMAGE_SCORES_WORKERS:-8}"
fi

# 4. Some commands print partial failures but exit 0: make them visible as a failed Job.
if grep -Eq "SKIPPED|RETRY LATER|could not be downloaded|orbits failed" "$LOG"; then
  echo "[daily] PARTIAL FAILURE: see lines above; the next run (or a Job retry) fills the gaps"
  exit 3
fi
echo "[daily] $(date -u +%H:%M:%S) done"
