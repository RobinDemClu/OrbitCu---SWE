#!/usr/bin/env bash
# OrbitCu historical backfill, separate from the daily run (the report, section Deployment).
#
#   backfill.sh firms  2019-01 2026-10     VIIRS months   -> statusmap (cache/firms_hist)
#   backfill.sh s5p    2022-01 2026-10     Sentinel-5P    -> s5p-batch (output/s5p_batch)
#   backfill.sh images 2018    2025        image scores   -> image-scores (output/image_scores)
#
# Same lock, step report, JSON summary and empty-month guard as daily.sh, so a backfill and a
# daily run never write /work at the same time. Resumable: re-run the same command after a
# failure, finished months/years are skipped by the CLI. ORBITCU_SITES and
# ORBITCU_IMAGE_SCORES_SENSORS apply as in daily.sh.
set -Euo pipefail
. "$(dirname "$(readlink -f "$0")")/lib.sh"

usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
[ $# -eq 3 ] || usage
src="$1" start="$2" end="$3"
case "$src" in
  firms|s5p) [[ "$start" =~ ^[0-9]{4}-[0-9]{2}$ && "$end" =~ ^[0-9]{4}-[0-9]{2}$ ]] || { echo "months must be YYYY-MM"; exit 2; } ;;
  images)    [[ "$start" =~ ^[0-9]{4}$ && "$end" =~ ^[0-9]{4}$ ]] || { echo "years must be YYYY"; exit 2; } ;;
  *) usage ;;
esac
[[ "$start" < "$end" || "$start" == "$end" ]] || { echo "start ($start) is after end ($end)"; exit 2; }

init_run backfill
acquire_lock
sites=()
[ -n "${ORBITCU_SITES:-}" ] && read -r -a sites <<< "--sites ${ORBITCU_SITES}"
echo "[backfill] $src from $start to $end"

case "$src" in
  firms)
    if [ -z "${FIRMS_MAP_KEY:-}" ] && [ "${ORBITCU_DRY_RUN:-0}" != "1" ]; then
      not_run firms failed "FIRMS_MAP_KEY is not set (Secret orbitcu-credentials)"
    else
      # the map of a backfill goes to /tmp: output/status_map.html stays the daily one
      step firms statusmap --start "$start" --end "$end" --firms-dir cache/firms_hist \
          --out /tmp/backfill_status_map.html --workers "${ORBITCU_FIRMS_WORKERS:-4}"
    fi ;;
  s5p)
    step s5p s5p-batch --start "$start" --end "$end" --out output --workers "${ORBITCU_S5P_WORKERS:-4}" "${sites[@]}"
    s5p_empty_month_guard s5p ;;
  images)
    read -r -a sensors <<< "${ORBITCU_IMAGE_SCORES_SENSORS:-sentinel2 landsat}"
    step images image-scores --start-year "$start" --end-year "$end" --sensors "${sensors[@]}" \
        --out output/image_scores --workers "${ORBITCU_IMAGE_SCORES_WORKERS:-8}" "${sites[@]}" ;;
esac

finish_run
