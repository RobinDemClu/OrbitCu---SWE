#!/usr/bin/env bash
# OrbitCu daily pipeline, run by the CronJob orbitcu-daily (docs/OPERATIONS.md).
#
# Runs only existing orbitcu CLI commands, one after the other (they share /work and the CLI
# has no locking), each as an independent step: a failing source does not stop the others.
# Every command is incremental: finished months/years already on disk are skipped by the CLI,
# so a retry or a re-run is cheap and safe. Exit code: 0 all steps ok, 3 partial (a command
# reported gaps), 1 a step failed, 75 another run holds the lock, 143 terminated.
#
# Settings (ConfigMap orbitcu-config):
#   ORBITCU_STEPS              firms s5p images map   steps to run (subset allowed)
#   ORBITCU_RESULTS_DIR        results            folder read by the results map (map step)
#   ORBITCU_STATUSMAP_MONTHS   12                 months covered by the status map
#   ORBITCU_SITES              (all)              site ids for s5p-batch and image-scores
#   ORBITCU_RUN_IMAGE_SCORES   weekly             daily | weekly (Mondays) | never
#   ORBITCU_IMAGE_SCORES_SENSORS  sentinel2 landsat
#   ORBITCU_FIRMS_WORKERS / ORBITCU_S5P_WORKERS / ORBITCU_IMAGE_SCORES_WORKERS  4 / 4 / 8
#   ORBITCU_DRY_RUN            0                  1 = print the commands, run none
#   (see lib.sh for the lock, notification and test settings)
# Keys (Secret orbitcu-credentials): FIRMS_MAP_KEY (firms step), CDSAPI_KEY (not used daily).
set -Euo pipefail
. "$(dirname "$(readlink -f "$0")")/lib.sh"

init_run daily
acquire_lock

month_start="$(date -u -d "$TODAY" +%Y-%m-01)"
cur="$(date -u -d "$TODAY" +%Y-%m)"
prev="$(date -u -d "${month_start} -1 month" +%Y-%m)"
first="$(date -u -d "${month_start} -$(( ${ORBITCU_STATUSMAP_MONTHS:-12} - 1 )) month" +%Y-%m)"
day="$(date -u -d "$TODAY" +%-d)"
dow="$(date -u -d "$TODAY" +%u)"   # 1 = Monday
year="$(date -u -d "$TODAY" +%Y)"
steps=" ${ORBITCU_STEPS:-firms s5p images map} "
sites=()
[ -n "${ORBITCU_SITES:-}" ] && read -r -a sites <<< "--sites ${ORBITCU_SITES}"
echo "[daily] current month $cur, previous $prev, steps:${steps}"

# 1. VIIRS heat (NASA FIRMS) -> cache/firms_hist/<site>/<month>.parquet + output/status_map.html
#    statusmap never refreshes a past month once cached, so on days 1-5 the previous month is
#    downloaded again first, to pick up its last hours.
if [[ "$steps" == *" firms "* ]]; then
  if [ -z "${FIRMS_MAP_KEY:-}" ] && [ "${ORBITCU_DRY_RUN:-0}" != "1" ]; then
    not_run firms failed "FIRMS_MAP_KEY is not set (Secret orbitcu-credentials)"
  else
    if [ "$day" -le 5 ]; then
      step firms-refresh statusmap --start "$prev" --end "$prev" --refresh --firms-dir cache/firms_hist \
          --out /tmp/refresh_status_map.html --workers "${ORBITCU_FIRMS_WORKERS:-4}"
    fi
    step firms statusmap --start "$first" --end "$cur" --firms-dir cache/firms_hist \
        --out output/status_map.html --json output/status_map.json --workers "${ORBITCU_FIRMS_WORKERS:-4}"
  fi
fi

# 2. Sentinel-5P SO2 -> output/s5p_batch/<month>.parquet (unfinished months are redone)
if [[ "$steps" == *" s5p "* ]]; then
  step s5p s5p-batch --start "$prev" --end "$cur" --out output --workers "${ORBITCU_S5P_WORKERS:-4}" "${sites[@]}"
  s5p_empty_month_guard s5p
fi

# 3. Sentinel-2 / Landsat heat scores -> output/image_scores/ (each call rescores the whole
#    current year, so it is weekly by default; the previous year stays open until 31 January)
if [[ "$steps" == *" images "* ]]; then
  case "${ORBITCU_RUN_IMAGE_SCORES:-weekly}" in
    daily) due=1 ;; weekly) [ "$dow" = "1" ] && due=1 || due=0 ;; *) due=0 ;;
  esac
  if [ "$due" = "1" ]; then
    start_year="$year"; [ "$(date -u -d "$TODAY" +%m)" = "01" ] && start_year=$(( year - 1 ))
    read -r -a sensors <<< "${ORBITCU_IMAGE_SCORES_SENSORS:-sentinel2 landsat}"
    step images image-scores --start-year "$start_year" --end-year "$year" --sensors "${sensors[@]}" \
        --out output/image_scores --workers "${ORBITCU_IMAGE_SCORES_WORKERS:-8}" "${sites[@]}"
  else
    not_run images skipped "not due today (ORBITCU_RUN_IMAGE_SCORES=${ORBITCU_RUN_IMAGE_SCORES:-weekly})"
  fi
fi

# 4. Results map (orbitcu sitemap) -> output/carte_statut_fonderies.html
#    Reads result files only (activity index, production estimates, image scores, SO2, trading)
#    from ORBITCU_RESULTS_DIR. Those files are made by scripts/ (not automated yet) and reach
#    /work through durable storage (restore step); the map is skipped while the folder is absent.
if [[ "$steps" == *" map "* ]]; then
  results="${ORBITCU_RESULTS_DIR:-results}"
  if [ -d "$results/activity_index" ]; then
    step map sitemap --data "$results" --out output/carte_statut_fonderies.html
  else
    not_run map skipped "no results folder $results/activity_index (copy the project data folder there)"
  fi
fi

# Documented placeholders: not automated, and the run does not pretend otherwise.
not_automated "so2-copper: needs output/era5_ts/, which no CLI command produces (docs/IMPLEMENTATION_STATUS.md, gap G1)"
not_automated "era5: 'orbitcu era5' never refreshes a month once downloaded and overwrites era5.parquet (audit R6)"
not_automated "fusion, activity index, copper estimate, trading: no CLI command yet (scripts/ only)"

finish_run
