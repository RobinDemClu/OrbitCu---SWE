#!/bin/sh
# OrbitCu durable storage adapter (the report, section Deployment). POSIX sh + rclone.
#
#   storage_sync.sh upload     copy new/changed local files to durable storage
#   storage_sync.sh restore    copy files missing locally back from durable storage
#   storage_sync.sh verify     check that every local file is in durable storage, identical
#   storage_sync.sh size       object count and size of the current copy and of old versions
#   storage_sync.sh versions   list the version folders (one per upload that replaced files)
#   storage_sync.sh backup     copy the durable copy to a SECOND storage (BACKUP_REMOTE)
#   storage_sync.sh verify-backup  check that the second storage holds every stored file
#
# Restore from the backup = the normal restore with RCLONE_REMOTE set to the backup remote
# (the layout is the same).
#
# Never deletes anything: there is deliberately no "sync" command. A file that
# an upload would replace is first moved to <dataset>/versions/<UTC time>/.
#
# Settings (environment variables):
#   RCLONE_REMOTE  required  rclone remote and container/bucket, e.g. orbitcu-blob:orbitcu
#   DATASET        work      name of the data set in the container (work, project-data, ...)
#   LOCAL_DIR      /work     local folder of that data set
#   EXCLUDE_FILE   $LOCAL_DIR/logs/storage/exclude.txt  damaged files (check_files.py); optional
#   DRY_RUN        0         1 = show what would be copied, change nothing
#   KEEP_VERSIONS  1         1 = move replaced files to versions/ (needs delete permission);
#                            0 = overwrite in place, for a credential WITHOUT delete permission:
#                                then only the storage's own versioning keeps old copies
#   BACKUP_REMOTE            second storage for backup / verify-backup, e.g. backup:orbitcu-backup
#                            (another account, provider or an external drive; never the same remote)
#   RCLONE_CONFIG            path of rclone.conf (read by rclone itself)
#
# Remote layout:
#   <RCLONE_REMOTE>/<DATASET>/current/...                 mirror of LOCAL_DIR (never pruned)
#   <RCLONE_REMOTE>/<DATASET>/versions/<UTC time>/...     files replaced by that upload
#   <RCLONE_REMOTE>/<DATASET>/history/upload-<UTC time>.json  counts before/after each upload
set -eu

cmd="${1:-}"
DATASET="${DATASET:-work}"
LOCAL_DIR="${LOCAL_DIR:-/work}"
EXCLUDE_FILE="${EXCLUDE_FILE:-$LOCAL_DIR/logs/storage/exclude.txt}"
DRY_RUN="${DRY_RUN:-0}"
KEEP_VERSIONS="${KEEP_VERSIONS:-1}"

die() { echo "storage_sync: ERROR: $*" >&2; exit "${2:-1}"; }
log() { echo "storage_sync: $*"; }

[ -n "${RCLONE_REMOTE:-}" ] || die "RCLONE_REMOTE is not set (example: orbitcu-blob:orbitcu)" 2
case "$RCLONE_REMOTE" in *:*) ;; *) die "RCLONE_REMOTE must look like <remote>:<container>, got '$RCLONE_REMOTE'" 2 ;; esac
case "$DATASET" in ""|*/*|*..*) die "DATASET must be a simple name, got '$DATASET'" 2 ;; esac
command -v rclone > /dev/null 2>&1 || die "rclone is not installed" 2

# rclone may rewrite its config file while it runs (seen with a real Azure SAS URL: "Failed to save
# config ... read-only file system"). In Kubernetes the file is a read-only Secret, so work on a
# private copy in /tmp (mode 600, removed at exit). Nothing changes when the file is writable.
if [ -n "${RCLONE_CONFIG:-}" ] && [ -f "$RCLONE_CONFIG" ] && [ ! -w "$RCLONE_CONFIG" ]; then
  conf_copy="$(umask 077 && mktemp "${TMPDIR:-/tmp}/rclone-conf.XXXXXX")" || die "cannot create a private copy of $RCLONE_CONFIG in ${TMPDIR:-/tmp}" 2
  trap 'rm -f "$conf_copy"' EXIT
  cp "$RCLONE_CONFIG" "$conf_copy" || die "cannot read $RCLONE_CONFIG" 2
  RCLONE_CONFIG="$conf_copy"; export RCLONE_CONFIG
fi

REMOTE_BASE="${RCLONE_REMOTE%/}/$DATASET"
CURRENT="$REMOTE_BASE/current"
TS="$(date -u +%Y%m%dT%H%M%SZ)"

dry=""
[ "$DRY_RUN" = "1" ] && dry="--dry-run"

# rclone filter options shared by upload and verify
# .orbitcu.lock/ = the run lock of daily.sh/backfill.sh: never stored, never restored
set -- --exclude "*.tmp" --exclude "*.part" --exclude "/.orbitcu.lock/**"
if [ -s "$EXCLUDE_FILE" ]; then
  set -- "$@" --exclude-from "$EXCLUDE_FILE"
  log "skipping $(wc -l < "$EXCLUDE_FILE" | tr -d ' ') damaged file(s) listed in $EXCLUDE_FILE"
fi

count_of() {  # number of objects under a remote path (0 when it does not exist yet)
  out="$(rclone size --json "$1" 2> /dev/null || echo '{"count":0}')"
  echo "$out" | sed -n 's/.*"count":[ ]*\([0-9][0-9]*\).*/\1/p'
}

case "$cmd" in
  upload)
    [ -d "$LOCAL_DIR" ] || die "local folder $LOCAL_DIR does not exist"
    if [ -z "$(ls -A "$LOCAL_DIR" 2> /dev/null)" ]; then
      log "WARNING: $LOCAL_DIR is empty, nothing to upload (durable storage is left unchanged)"
    fi
    before="$(count_of "$CURRENT")"
    if [ "$KEEP_VERSIONS" = "0" ]; then
      log "upload $LOCAL_DIR -> $CURRENT (KEEP_VERSIONS=0: replaced files are overwritten;" \
          "old copies exist only if the storage account has blob versioning enabled)"
      rclone copy "$LOCAL_DIR" "$CURRENT" $dry --checksum --stats-one-line --stats 60s -v "$@"
    else
      log "upload $LOCAL_DIR -> $CURRENT (replaced files kept in $REMOTE_BASE/versions/$TS)"
      rclone copy "$LOCAL_DIR" "$CURRENT" $dry \
        --checksum --backup-dir "$REMOTE_BASE/versions/$TS" \
        --stats-one-line --stats 60s -v "$@"
    fi
    after="$(count_of "$CURRENT")"
    log "objects in current copy: before $before, after $after"
    if [ "$DRY_RUN" != "1" ]; then
      [ "${after:-0}" -ge "${before:-0}" ] || die "object count went DOWN ($before -> $after): investigate before any further upload" 4
      printf '{"utc":"%s","dataset":"%s","objects_before":%s,"objects_after":%s}\n' \
        "$TS" "$DATASET" "${before:-0}" "${after:-0}" | rclone rcat "$REMOTE_BASE/history/upload-$TS.json"
    fi
    ;;

  restore)
    mkdir -p "$LOCAL_DIR"
    log "restore $CURRENT -> $LOCAL_DIR (only files missing locally; local files are never overwritten)"
    rc=0
    rclone copy "$CURRENT" "$LOCAL_DIR" $dry --ignore-existing --stats-one-line --stats 60s -v || rc=$?
    if [ "$rc" -eq 3 ]; then
      # rclone exit code 3 = directory not found: the container/bucket itself does not exist.
      # (An existing but empty container restores nothing and succeeds.)
      die "container or bucket of '$RCLONE_REMOTE' not found: create it first (the report, section Deployment) or fix RCLONE_REMOTE" 3
    fi
    [ "$rc" -eq 0 ] || die "restore failed (rclone exit code $rc)" "$rc"
    ;;

  verify)
    log "verify every local file of $LOCAL_DIR is in $CURRENT with the same checksum"
    rclone check "$LOCAL_DIR" "$CURRENT" --one-way --checksum "$@"
    log "OK: durable storage holds every local file"
    ;;

  size)
    echo "current:  $(rclone size "$CURRENT" 2> /dev/null | tr '\n' ' ')"
    echo "versions: $(rclone size "$REMOTE_BASE/versions" 2> /dev/null | tr '\n' ' ')"
    ;;

  versions)
    rclone lsf --dirs-only "$REMOTE_BASE/versions" 2> /dev/null || true
    ;;

  backup|verify-backup)
    [ -n "${BACKUP_REMOTE:-}" ] || die "BACKUP_REMOTE is not set (second storage, e.g. backup:orbitcu-backup)" 2
    case "$BACKUP_REMOTE" in *:*) ;; *) die "BACKUP_REMOTE must look like <remote>:<container>, got '$BACKUP_REMOTE'" 2 ;; esac
    [ "${BACKUP_REMOTE%/}" != "${RCLONE_REMOTE%/}" ] || die "BACKUP_REMOTE must be a different storage than RCLONE_REMOTE" 2
    BACKUP_BASE="${BACKUP_REMOTE%/}/$DATASET"
    if [ "$cmd" = "verify-backup" ]; then
      log "verify every file of $CURRENT is in $BACKUP_BASE/current with the same checksum"
      rclone check "$CURRENT" "$BACKUP_BASE/current" --one-way --checksum
      log "OK: the backup holds every stored file"
      exit 0
    fi
    src="$(count_of "$CURRENT")"
    # an empty or unreachable primary (wrong credential, wrong name) must never look like a backup
    [ "${src:-0}" -gt 0 ] || die "primary copy $CURRENT is empty or unreachable: nothing backed up" 5
    before="$(count_of "$BACKUP_BASE/current")"
    log "backup $CURRENT ($src objects) -> $BACKUP_BASE/current (replaced files kept in $BACKUP_BASE/versions/$TS)"
    # --disable ServerSideAcrossConfigs: the data goes through this pod. Otherwise rclone asks the
    # backup storage to copy straight from the primary (same provider type), which needs the backup
    # account to read the primary and fails ("CannotVerifyCopySource"); copies INSIDE the backup
    # (replaced files kept in versions/) stay server-side.
    rclone copy "$CURRENT" "$BACKUP_BASE/current" $dry --checksum --disable ServerSideAcrossConfigs \
      --backup-dir "$BACKUP_BASE/versions/$TS" --stats-one-line --stats 60s -v
    after="$(count_of "$BACKUP_BASE/current")"
    log "objects in the backup: before $before, after $after (primary: $src)"
    if [ "$DRY_RUN" != "1" ]; then
      [ "${after:-0}" -ge "${before:-0}" ] || die "object count of the backup went DOWN ($before -> $after)" 4
      [ "${after:-0}" -ge "${src:-0}" ] || die "the backup holds fewer objects ($after) than the primary ($src)" 4
      printf '{"utc":"%s","dataset":"%s","primary_objects":%s,"backup_before":%s,"backup_after":%s}\n' \
        "$TS" "$DATASET" "$src" "${before:-0}" "${after:-0}" | rclone rcat "$BACKUP_BASE/history/backup-$TS.json"
    fi
    ;;

  *)
    sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
    [ -z "$cmd" ] && exit 2
    die "unknown command '$cmd'" 2
    ;;
esac
