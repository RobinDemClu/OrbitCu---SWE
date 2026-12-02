#!/usr/bin/env bash
# End-to-end test of the OrbitCu storage adapter against Azurite, the free local
# Azure Blob Storage emulator. No cloud account, no cost, no real keys.
#
#   bash infra/storage/test_storage_roundtrip.sh [ORBITCU_IMAGE]
#
# Needs Docker. ORBITCU_IMAGE defaults to orbitcu:dev (build it first). Images can
# be overridden with RCLONE_IMAGE and AZURITE_IMAGE (for example a registry mirror).
# Run by CI (.github/workflows/ci.yml, job "docker"); described in the report, section Deployment.
set -Eeuo pipefail

ORBITCU_IMAGE="${1:-${ORBITCU_IMAGE:-orbitcu:dev}}"
RCLONE_IMAGE="${RCLONE_IMAGE:-rclone/rclone:1.76.0}"
AZURITE_IMAGE="${AZURITE_IMAGE:-mcr.microsoft.com/azure-storage/azurite:3.38.0}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TMP="$(mktemp -d)"
WORK="$TMP/work"
AZ="orbitcu-azurite-$$"
UID_GID="$(id -u):$(id -g)"
# Throw-away storage account for this run only (no key is stored in the repository)
ACCOUNT="orbitcutest"
ACCOUNT_KEY="$(head -c 32 /dev/urandom | base64 | tr -d '\n')"
fails=0

cleanup() { docker rm -f "$AZ" > /dev/null 2>&1 || true; [ -n "${KEEP_TMP:-}" ] && echo "kept $TMP" || rm -rf "$TMP"; }
trap cleanup EXIT

pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; fails=$((fails + 1)); }
step() { echo; echo "== $*"; }

mkdir -p "$WORK" "$TMP/conf"
printf '[orbitcu-blob]\ntype = azureblob\naccount = %s\nkey = %s\nendpoint = http://127.0.0.1:10000/%s\n' \
  "$ACCOUNT" "$ACCOUNT_KEY" "$ACCOUNT" > "$TMP/conf/rclone.conf"

# storage_sync.sh inside the rclone image, sharing Azurite's network namespace (127.0.0.1:10000)
store() {
  docker run --rm --network "container:$AZ" --user "$UID_GID" -e HOME=/tmp \
    -e RCLONE_CONFIG=/conf/rclone.conf -e RCLONE_REMOTE=orbitcu-blob:orbitcu -e LOCAL_DIR=/work \
    -v "$TMP/conf:/conf" -v "$WORK:/work" -v "$REPO/infra/storage:/storage:ro" \
    --entrypoint sh "$RCLONE_IMAGE" /storage/storage_sync.sh "$@"
}
rcl() {
  docker run --rm --network "container:$AZ" --user "$UID_GID" -e HOME=/tmp \
    -e RCLONE_CONFIG=/conf/rclone.conf -v "$TMP/conf:/conf" "$RCLONE_IMAGE" "$@"
}
# Python inside the OrbitCu image (pyarrow, rasterio), with the repository's storage tools
py() {
  docker run --rm -i --user "$UID_GID" -e HOME=/tmp -v "$WORK:/work" \
    -v "$REPO/infra/storage:/storage:ro" --entrypoint python "$ORBITCU_IMAGE" "$@"
}
check_files() { py /storage/check_files.py /work --exclude-out /work/logs/storage/exclude.txt \
                  --inventory-out /work/logs/storage/inventory.csv; }
remote_count() { rcl size --json "orbitcu-blob:orbitcu/work/current" | sed -n 's/.*"count":\([0-9]*\).*/\1/p'; }
remote_md5() { rcl md5sum "orbitcu-blob:orbitcu/work/current/$1" | cut -d' ' -f1; }
tree_hash() {  # checksum of all data files except logs, damaged and temporary files
  (cd "$WORK" && find . -type f ! -path './logs/*' ! -name '*.tmp' ! -name '2026-08.parquet' -print0 \
     | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
}

step "Start Azurite ($AZURITE_IMAGE) and create the container"
docker run -d --name "$AZ" -e AZURITE_ACCOUNTS="$ACCOUNT:$ACCOUNT_KEY" "$AZURITE_IMAGE" azurite-blob --blobHost 0.0.0.0 --loose --skipApiVersionCheck > /dev/null
for _ in $(seq 1 30); do rcl lsd orbitcu-blob: > /dev/null 2>&1 && break; sleep 1; done
store restore > "$TMP/r0.log" 2>&1 && fail "restore against a missing container succeeded" \
  || { grep -q "not found: create it first" "$TMP/r0.log" && pass "missing container: restore fails with a clear message" || fail "missing-container message"; }
rcl mkdir orbitcu-blob:orbitcu
store restore > /dev/null 2>&1 && [ -z "$(ls -A "$WORK")" ] && pass "first run: restore from an empty container succeeds and restores nothing" \
  || fail "restore from an empty container"

step "Create a small data set with the CLI's real layout"
py - <<'EOF'
import numpy as np, pandas as pd, rasterio
from pathlib import Path
from rasterio.transform import from_origin
w = Path("/work")
def det(site, day):
    t = pd.Timestamp(day, tz="UTC")
    return pd.DataFrame({"site_id": [site], "acquired_at": [t], "available_at": [t + pd.Timedelta(hours=3)],
                         "pit_basis": ["latency_rule:firms_nrt"], "frp": [12.5]})
for m in ("2026-09", "2026-10", "2026-11"):
    p = w / f"cache/firms_hist/PL-GLOGOW/{m}.parquet"; p.parent.mkdir(parents=True, exist_ok=True)
    det("PL-GLOGOW", f"{m}-02T01:10").to_parquet(p)
p = w / "output/s5p_batch/2026-10.parquet"; p.parent.mkdir(parents=True)
pd.DataFrame({"site_id": ["PL-GLOGOW"], "so2_1km": [0.4]}).to_parquet(p)
p = w / "output/PL-GLOGOW/sentinel2/S2B_MSIL2A_20261003_T33UXT.tif"; p.parent.mkdir(parents=True)
with rasterio.open(p, "w", driver="GTiff", width=8, height=8, count=1, dtype="uint16",
                   crs="EPSG:32633", transform=from_origin(400000, 5730000, 10, 10)) as dst:
    dst.write(np.arange(64, dtype="uint16").reshape(1, 8, 8))
p = w / "output/image_scores/PL-GLOGOW_sentinel2_2026.parquet"; p.parent.mkdir(parents=True)
pd.DataFrame({"site_id": ["PL-GLOGOW"], "quality": ["clear"]}).to_parquet(p)
(w / "output/status_map.html").write_text("<html>map</html>")
good = (w / "cache/firms_hist/PL-GLOGOW/2026-10.parquet").read_bytes()
(w / "cache/firms_hist/PL-GLOGOW/2026-08.parquet").write_bytes(good[:-25])   # write killed midway
(w / "output/s5p_batch/2026-11.parquet.tmp").write_bytes(b"unfinished")
EOF
created="$(find "$WORK" -type f | wc -l)"
[ "$created" -eq 9 ] && pass "9 files created (1 truncated Parquet, 1 unfinished .tmp)" \
  || { fail "expected 9 test files, found $created"; exit 1; }

step "1. Pre-upload check"
out="$(check_files)"; echo "$out"
if grep -q "DAMAGED    cache/firms_hist/PL-GLOGOW/2026-08.parquet" <<< "$out" \
   && [ "$(wc -l < "$WORK/logs/storage/exclude.txt")" -eq 1 ]; then pass "truncated Parquet detected and excluded"; else fail "damaged file not detected"; fi
if grep -q "^output/status_map.html,FINAL" "$WORK/logs/storage/inventory.csv" \
   && grep -q "^cache/firms_hist/PL-GLOGOW/2026-10.parquet,RAW,viirs_firms,PL-GLOGOW,2026-10" "$WORK/logs/storage/inventory.csv"; then
  pass "inventory classifies RAW / FINAL with source, site and month"; else fail "inventory content"; fi
expected=$(( $(find "$WORK" -type f | wc -l) - 2 ))   # all files except the damaged one and the .tmp

step "2. Upload to durable storage"
store upload
n="$(remote_count)"
[ "$n" = "$expected" ] && pass "remote holds $n files (damaged and .tmp not uploaded)" || fail "remote count $n, expected $expected"
rcl lsf -R orbitcu-blob:orbitcu/work/current | grep -q "2026-08.parquet" && fail "damaged file was uploaded" || pass "damaged file not in remote"
store verify > /dev/null 2>&1 && pass "verify: every local file is in storage, same checksum" || fail "verify after upload"
hash_before="$(tree_hash)"

step "3. Lose the whole local copy (pod / PVC / laptop lost), then restore"
docker run --rm -v "$WORK:/work" --entrypoint sh "$RCLONE_IMAGE" -c 'rm -rf /work/* /work/.[!.]* 2>/dev/null || true'
[ -z "$(ls -A "$WORK")" ] && pass "local copy deleted" || fail "local copy not empty"
store restore
[ "$(tree_hash)" = "$hash_before" ] && pass "restored files are byte-identical (acquired_at / available_at preserved)" || fail "restored data differs"
py -c "import pandas as pd; d=pd.read_parquet('/work/cache/firms_hist/PL-GLOGOW/2026-10.parquet'); assert str(d.available_at[0])=='2026-10-02 04:10:00+00:00', d; print('available_at', d.available_at[0])" \
  && pass "no-look-ahead timestamps readable after restore" || fail "timestamps after restore"

step "4. Run the same upload again (retry / daily re-run)"
before="$(remote_count)"; store upload > "$TMP/up2.log" 2>&1
[ "$(remote_count)" = "$before" ] && pass "no duplicate objects ($before)" || fail "object count changed on a no-op upload"
[ -z "$(rcl lsf orbitcu-blob:orbitcu/work/versions 2>/dev/null)" ] && pass "no version folder created: nothing was replaced" || fail "versions created on a no-op upload"

step "5. A file changes (the current month is downloaded again)"
old_md5="$(remote_md5 cache/firms_hist/PL-GLOGOW/2026-11.parquet)"
py -c "
import pandas as pd; p='/work/cache/firms_hist/PL-GLOGOW/2026-11.parquet'
d=pd.read_parquet(p); pd.concat([d, d.assign(frp=30.0)]).to_parquet(p)"
store upload > /dev/null
new_md5="$(remote_md5 cache/firms_hist/PL-GLOGOW/2026-11.parquet)"
[ "$new_md5" != "$old_md5" ] && pass "current copy updated" || fail "current copy not updated"
vdir="$(rcl lsf orbitcu-blob:orbitcu/work/versions | head -1)"
kept="$(rcl md5sum "orbitcu-blob:orbitcu/work/versions/${vdir}cache/firms_hist/PL-GLOGOW/2026-11.parquet" | cut -d' ' -f1)"
[ -n "$vdir" ] && [ "$kept" = "$old_md5" ] && pass "previous version kept in versions/$vdir" || fail "previous version not kept"

step "6. A file is deleted locally"
before="$(remote_count)"
rm -f "$WORK/output/status_map.html"
store upload > /dev/null
[ "$(remote_count)" = "$before" ] && rcl lsf orbitcu-blob:orbitcu/work/current/output | grep -q status_map.html \
  && pass "nothing deleted in durable storage" || fail "a remote file disappeared"

step "7. A good file is damaged locally (killed write over an existing month)"
good_md5="$(remote_md5 cache/firms_hist/PL-GLOGOW/2026-09.parquet)"
truncate -s 10 "$WORK/cache/firms_hist/PL-GLOGOW/2026-09.parquet"
check_files > /dev/null
store upload > /dev/null
[ "$(remote_md5 cache/firms_hist/PL-GLOGOW/2026-09.parquet)" = "$good_md5" ] \
  && pass "damaged local file did not overwrite the good remote copy" || fail "good remote copy was overwritten"
rm "$WORK/cache/firms_hist/PL-GLOGOW/2026-09.parquet"; store restore > /dev/null
[ "$(md5sum < "$WORK/cache/firms_hist/PL-GLOGOW/2026-09.parquet" | cut -d' ' -f1)" = "$good_md5" ] \
  && pass "repair: delete the damaged file, restore brings the good copy back" || fail "repair by restore"

step "7b. The run lock of daily.sh is never stored"
mkdir -p "$WORK/.orbitcu.lock"; echo "run_id=test" > "$WORK/.orbitcu.lock/owner"
store upload > /dev/null 2>&1
rcl lsf -R orbitcu-blob:orbitcu/work/current | grep -q "orbitcu.lock" && fail "the run lock was uploaded" || pass "the run lock (.orbitcu.lock/) is not uploaded"
rm -rf "$WORK/.orbitcu.lock"

step "8. Upload history and dry run"
[ "$(rcl lsf orbitcu-blob:orbitcu/work/history | wc -l)" -ge 4 ] && pass "one history record per upload" || fail "history records"
before="$(remote_count)"; touch "$WORK/output/new-file.csv"
DRY=$(docker run --rm --network "container:$AZ" --user "$UID_GID" -e HOME=/tmp -e DRY_RUN=1 \
  -e RCLONE_CONFIG=/conf/rclone.conf -e RCLONE_REMOTE=orbitcu-blob:orbitcu -e LOCAL_DIR=/work \
  -v "$TMP/conf:/conf" -v "$WORK:/work" -v "$REPO/infra/storage:/storage:ro" \
  --entrypoint sh "$RCLONE_IMAGE" /storage/storage_sync.sh upload 2>&1 || true)
[ "$(remote_count)" = "$before" ] && pass "DRY_RUN=1 changes nothing" || fail "dry run uploaded files"

step "9. Safety checks"
docker run --rm -e RCLONE_REMOTE=orbitcu-blob:orbitcu -v "$REPO/infra/storage:/storage:ro" --entrypoint sh "$RCLONE_IMAGE" /storage/storage_sync.sh sync > /dev/null 2>&1 \
  && fail "'sync' accepted" || pass "there is no 'sync' command (refused)"
docker run --rm -v "$REPO/infra/storage:/storage:ro" --entrypoint sh "$RCLONE_IMAGE" /storage/storage_sync.sh upload > /dev/null 2>&1 \
  && fail "upload without RCLONE_REMOTE accepted" || pass "missing RCLONE_REMOTE refused"

step "10. Least-privilege credential: container SAS WITHOUT delete permission (sp=racwl)"
# Service SAS signed with the standard library (same signature as the Azure SDK), using this
# run's throw-away account key.
docker run --rm -i -e ACCOUNT="$ACCOUNT" -e ACCOUNT_KEY="$ACCOUNT_KEY" --entrypoint python "$ORBITCU_IMAGE" - \
  > "$TMP/conf/sas.conf" <<'EOF'
import base64, hashlib, hmac, os, urllib.parse
key, acct = os.environ["ACCOUNT_KEY"], os.environ["ACCOUNT"]
cont, perm, exp, ver = "orbitcu", "racwl", "2099-01-01T00:00:00Z", "2026-10-06"
to_sign = "\n".join([perm, "", exp, f"/blob/{acct}/{cont}", "", "", "", ver, "c", "", "", "", "", "", "", ""])
sig = base64.b64encode(hmac.new(base64.b64decode(key), to_sign.encode(), hashlib.sha256).digest()).decode()
q = urllib.parse.urlencode({"sv": ver, "se": exp, "sr": "c", "sp": perm, "sig": sig})
print(f"[orbitcu-blob]\ntype = azureblob\nsas_url = http://127.0.0.1:10000/{acct}/{cont}?{q}")
EOF
sas_store() {
  docker run --rm --network "container:$AZ" --user "$UID_GID" -e HOME=/tmp -e DATASET=sas \
    -e RCLONE_CONFIG=/conf/sas.conf -e RCLONE_REMOTE=orbitcu-blob:orbitcu -e LOCAL_DIR=/work \
    -e KEEP_VERSIONS="${KEEP_VERSIONS:-1}" \
    -v "$TMP/conf:/conf" -v "$WORK:/work" -v "$REPO/infra/storage:/storage:ro" \
    --entrypoint sh "$RCLONE_IMAGE" /storage/storage_sync.sh "$@"
}
sas_md5() { rcl md5sum "orbitcu-blob:orbitcu/sas/current/$1" | cut -d' ' -f1; }
sas_store upload > /dev/null 2>&1 && pass "first upload works without delete permission" || fail "first upload with a no-delete SAS"
v1="$(sas_md5 output/new-file.csv)"
echo "changed" > "$WORK/output/new-file.csv"
sas_store upload > /dev/null 2>&1 && fail "KEEP_VERSIONS=1 upload of a changed file succeeded without delete permission" \
  || pass "KEEP_VERSIONS=1 + no-delete SAS: upload of a changed file fails (moving the old version needs delete)"
[ "$(sas_md5 output/new-file.csv)" = "$v1" ] && pass "after that failure the stored copy is unchanged (nothing lost)" || fail "stored copy changed after a failed upload"
KEEP_VERSIONS=0 sas_store upload > /dev/null 2>&1 && [ "$(sas_md5 output/new-file.csv)" != "$v1" ] \
  && pass "KEEP_VERSIONS=0 + no-delete SAS: changed file uploaded (old copy only via Azure blob versioning)" \
  || fail "KEEP_VERSIONS=0 upload with a no-delete SAS"
docker run --rm --network "container:$AZ" -e RCLONE_CONFIG=/conf/sas.conf -v "$TMP/conf:/conf" "$RCLONE_IMAGE" \
  deletefile orbitcu-blob:orbitcu/sas/current/output/new-file.csv > /dev/null 2>&1 \
  && fail "a no-delete SAS could delete a blob" || pass "a direct delete is refused with this SAS"

step "11. Second copy (backup) on another storage, then loss of the whole primary storage"
mkdir -p "$TMP/backup"
printf '[orbitcu-backup]\ntype = local\n' >> "$TMP/conf/rclone.conf"
bk() {  # storage_sync.sh with a backup remote = a local folder (stands for an external drive)
  docker run --rm --network "container:$AZ" --user "$UID_GID" -e HOME=/tmp \
    -e RCLONE_CONFIG=/conf/rclone.conf -e RCLONE_REMOTE="${PRIMARY:-orbitcu-blob:orbitcu}" \
    -e BACKUP_REMOTE=orbitcu-backup:/backup -e LOCAL_DIR=/work \
    -v "$TMP/conf:/conf" -v "$WORK:/work" -v "$TMP/backup:/backup" -v "$REPO/infra/storage:/storage:ro" \
    --entrypoint sh "$RCLONE_IMAGE" /storage/storage_sync.sh "$@"
}
rc=0; PRIMARY=orbitcu-blob:no-such-container bk backup > "$TMP/b0.log" 2>&1 || rc=$?
[ "$rc" -eq 5 ] && grep -q "empty or unreachable" "$TMP/b0.log" \
  && pass "backup from an unreachable/empty primary is refused (exit 5), never a silent empty backup" || fail "backup from a bad primary: exit $rc"
docker run --rm -e RCLONE_REMOTE=orbitcu-blob:orbitcu -e BACKUP_REMOTE=orbitcu-blob:orbitcu -v "$REPO/infra/storage:/storage:ro" \
  --entrypoint sh "$RCLONE_IMAGE" /storage/storage_sync.sh backup > /dev/null 2>&1 \
  && fail "backup onto the primary itself accepted" || pass "backup onto the primary itself refused"
primary="$(remote_count)"
bk backup > "$TMP/b1.log" 2>&1 && pass "backup to the second storage" || fail "backup run"
nb="$(find "$TMP/backup/work/current" -type f | wc -l)"
[ "$nb" = "$primary" ] && pass "backup holds all $nb stored files" || fail "backup holds $nb files, primary $primary"
bk verify-backup > /dev/null 2>&1 && pass "verify-backup: same files, same checksums" || fail "verify-backup"
rcl deletefile orbitcu-blob:orbitcu/work/current/output/status_map.html
bk backup > /dev/null 2>&1
[ -f "$TMP/backup/work/current/output/status_map.html" ] && pass "a file deleted by mistake in the primary is still in the backup" || fail "backup lost a file"
ls "$TMP/backup/work/history/" | grep -q "^backup-" && pass "backup history record written" || fail "backup history"
step "11b. Disaster: the primary container AND the local copy are lost; restore from the backup"
expected_tree="$(cd "$TMP/backup/work/current" && find . -type f ! -path './logs/*' -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)"
rcl purge orbitcu-blob:orbitcu
docker run --rm -v "$WORK:/work" --entrypoint sh "$RCLONE_IMAGE" -c 'rm -rf /work/* /work/.[!.]* 2>/dev/null || true'
[ "$(rcl lsd orbitcu-blob: 2>/dev/null | grep -c orbitcu)" = 0 ] && [ -z "$(ls -A "$WORK")" ] && pass "primary container and local copy destroyed" || fail "disaster set-up"
PRIMARY=orbitcu-backup:/backup bk restore > /dev/null 2>&1
got="$(cd "$WORK" && find . -type f ! -path './logs/*' -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)"
[ "$got" = "$expected_tree" ] && pass "restore from the backup: every file back, byte-identical" || fail "restore from the backup differs"

echo
if [ "$fails" -ne 0 ]; then echo "Storage round-trip test: $fails check(s) FAILED"; exit 1; fi
echo "Storage round-trip test: all checks passed"
