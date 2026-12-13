#!/usr/bin/env bash
# OrbitCu daily pipeline, run by the CronJob orbitcu-daily (report, section Deployment).
#
# Runs only existing orbitcu CLI commands, one after the other (they share /work and the CLI
# has no locking), each as an independent step: a failing source does not stop the others.
# Every command is incremental: finished months/years already on disk are skipped by the CLI,
# so a retry or a re-run is cheap and safe. Exit code: 0 all steps ok, 3 partial (a command
# reported gaps), 1 a step failed, 75 another run holds the lock, 143 terminated.
#
# Settings (ConfigMap orbitcu-config):
#   ORBITCU_STEPS              firms firms-noaa20 s5p images era5 so2 index nowcast signal map
#                                                 steps to run (subset allowed)
#   ORBITCU_RESULTS_DIR        results            results folder: updated by index/nowcast/signal, read by map
#   ORBITCU_ERA5_START         2022-01-01         first day of the ERA5 point series (era5 step)
#   ORBITCU_RUN_SO2            weekly             daily | weekly (Mondays) | never
#   ORBITCU_ERA5_WORKERS       2                  parallel CDS requests (the CDS limits queued requests)
#   ORBITCU_STATUSMAP_MONTHS   12                 months covered by the status map
#   ORBITCU_STATUSMAP_NOAA20_FROM  2026-11        first month the status map reads from NOAA-20
#                                                 (S-NPP has sent almost no detections since then)
#   ORBITCU_SITES              (all)              site ids for s5p-batch and image-scores
#   ORBITCU_RUN_IMAGE_SCORES   weekly             daily | weekly (Mondays) | never
#   ORBITCU_IMAGE_SCORES_SENSORS  sentinel2 landsat
#   ORBITCU_FIRMS_WORKERS / ORBITCU_S5P_WORKERS / ORBITCU_IMAGE_SCORES_WORKERS  4 / 4 / 8
#   ORBITCU_DRY_RUN            0                  1 = print the commands, run none
#   (see lib.sh for the lock, notification and test settings)
# Keys (Secret orbitcu-credentials): FIRMS_MAP_KEY (firms steps), CDSAPI_KEY (era5 step).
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
steps=" ${ORBITCU_STEPS:-firms firms-noaa20 s5p images era5 so2 index nowcast signal map} "
results="${ORBITCU_RESULTS_DIR:-results}"
sites=()
[ -n "${ORBITCU_SITES:-}" ] && read -r -a sites <<< "--sites ${ORBITCU_SITES}"
echo "[daily] current month $cur, previous $prev, steps:${steps}"

# 1. VIIRS heat (NASA FIRMS, S-NPP) -> cache/firms_hist/<site>/<month>.parquet (kept for the
#    trading signal and the index; the published map is built by step 1b)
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
        --out /tmp/status_map_snpp.html --workers "${ORBITCU_FIRMS_WORKERS:-4}"
  fi
fi

# 1b. VIIRS heat from the second satellite (NOAA-20) -> cache/firms_hist_noaa20/, from
#     ORBITCU_STATUSMAP_NOAA20_FROM (older months are in the stored activity index), and the
#     published status map output/status_map.html: S-NPP months before that month, NOAA-20 after.
#     Used with S-NPP by the index step.
if [[ "$steps" == *" firms-noaa20 "* ]]; then
  if [ -z "${FIRMS_MAP_KEY:-}" ] && [ "${ORBITCU_DRY_RUN:-0}" != "1" ]; then
    not_run firms-noaa20 failed "FIRMS_MAP_KEY is not set (Secret orbitcu-credentials)"
  else
    n20_from="${ORBITCU_STATUSMAP_NOAA20_FROM:-2026-11}"
    [[ "$n20_from" < "$first" ]] && n20_from="$first"
    [[ "$n20_from" > "$cur" ]] && n20_from="$cur"
    if [ "$day" -le 5 ]; then
      step firms-noaa20-refresh statusmap --sensor VIIRS_NOAA20 --start "$prev" --end "$prev" --refresh \
          --firms-dir cache/firms_hist_noaa20 --out /tmp/refresh_status_map_noaa20.html --workers "${ORBITCU_FIRMS_WORKERS:-4}"
    fi
    step firms-noaa20 statusmap --sensor VIIRS_NOAA20 --start "$n20_from" --end "$cur" \
        --firms-dir cache/firms_hist_noaa20 --earlier-dir cache/firms_hist --earlier-from "$first" \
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

# 4. ERA5 point series (wind for SO2, cloud cover for VIIRS) -> output/era5_ts/, output/era5_tcc/
#    Each call adds only the days after the last file of each site, up to 6 days ago (ERA5 delay).
if [[ "$steps" == *" era5 "* ]]; then
  if [ -z "${CDSAPI_KEY:-}" ] && [ "${ORBITCU_DRY_RUN:-0}" != "1" ]; then
    not_run era5 failed "CDSAPI_KEY is not set (Secret orbitcu-credentials)"
  else
    step era5 era5-update --out output --start "${ORBITCU_ERA5_START:-2022-01-01}" --workers "${ORBITCU_ERA5_WORKERS:-2}"
  fi
fi

# 5. SO2 emission per site and month, copper estimate from it -> output/so2_copper/
#    Refits every month on disk, so it is weekly by default.
if [[ "$steps" == *" so2 "* ]]; then
  case "${ORBITCU_RUN_SO2:-weekly}" in
    daily) due=1 ;; weekly) [ "$dow" = "1" ] && due=1 || due=0 ;; *) due=0 ;;
  esac
  if [ "$due" != "1" ]; then
    not_run so2 skipped "not due today (ORBITCU_RUN_SO2=${ORBITCU_RUN_SO2:-weekly})"
  elif ! ls output/s5p_batch/*.parquet > /dev/null 2>&1 || [ ! -d output/era5_ts ]; then
    not_run so2 skipped "needs output/s5p_batch/ and output/era5_ts/ (s5p and era5 steps)"
  else
    step so2 so2-copper --data output --out output/so2_copper "${sites[@]}"
  fi
fi

# 6-8. Steps that update the stored results in ORBITCU_RESULTS_DIR. The folder holds the full
#    history (copied once from the project data folder, then kept by durable storage); each run
#    adds the new days and recomputes the recent weeks only.
#    index:   weekly running/stopped status per smelter, activity index, dated stops
#    nowcast: China monthly output estimate for months without an official figure yet
#    signal:  weekly position of the trading candidate (Americas share -> Japanese cable makers)
have_results=0; [ -d "$results/activity_index" ] && have_results=1
no_results="no results folder $results/activity_index (copy the project data folder there)"
if [[ "$steps" == *" index "* ]]; then
  if [ "$have_results" = 1 ]; then
    step index activity-index --results "$results" --firms-dir cache/firms_hist \
        --firms-dir-noaa20 cache/firms_hist_noaa20 --tcc-dir output/era5_tcc --scores-dir output/image_scores
  else
    not_run index skipped "$no_results"
  fi
fi
for pair in "nowcast nowcast-china" "signal trading-signal"; do
  read -r name cmd <<< "$pair"
  if [[ "$steps" == *" $name "* ]]; then
    if [ "$have_results" = 1 ]; then step "$name" "$cmd" --results "$results"; else not_run "$name" skipped "$no_results"; fi
  fi
done

# 9. Results map (orbitcu sitemap) -> output/carte_statut_fonderies.html, from the updated results
if [[ "$steps" == *" map "* ]]; then
  if [ "$have_results" = 1 ]; then
    step map sitemap --data "$results" --out output/carte_statut_fonderies.html
  else
    not_run map skipped "$no_results"
  fi
fi

# Not automated: market prices (no free price source reachable from the cluster) and the
# official statistics used by the nowcast (updated by hand in data/reference/official_stats.csv).
not_automated "prices: the trading backtest needs market prices, which are downloaded by hand"
not_automated "official statistics: data/reference/official_stats.csv is updated by hand when published"

finish_run
