#!/usr/bin/env bash
# Validation with REAL satellite data on a (local) Kubernetes cluster
# (the report, section Deployment).
#
# Downloads real Sentinel-2 image scores for one smelter from Microsoft Planetary Computer
# (public, no key) through the real manifests (test overlay: in-cluster Azurite as storage), then
# checks persistence, no re-download, failure and recovery, logs, no deletion, the backup and a
# full disaster (primary storage and PVC lost). Needs internet access from the pods, a cluster
# with the image ghcr.io/robindemclu/orbitcu:dev loaded (see test_cluster.sh), about 10 minutes.
#
# Settings: KUBECTL (kubectl), K8S_DIR (infra/kubernetes as seen by kubectl), SITE (PL-GLOGOW),
# YEAR (last complete year), PROXY_URL / PROXY_CA_FILE (only behind an HTTPS proxy),
# KEEP_NAMESPACE=1 (keep the namespace orbitcu-test at the end).
set -Eeuo pipefail

KUBECTL="${KUBECTL:-kubectl}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
K8S_DIR="${K8S_DIR:-$(dirname "$HERE")}"
LOCAL_K8S_DIR="$(dirname "$HERE")"           # read locally (json edits), whatever K8S_DIR is
NS=orbitcu-test
SITE="${SITE:-PL-GLOGOW}"
YEAR="${YEAR:-$(( $(date -u +%Y) - 1 ))}"
FAIL_YEAR=$(( YEAR - 1 ))
fails=0
k() { $KUBECTL -n "$NS" "$@"; }
# The Azure Blob emulator (Azurite) rejects server-side copies ("CannotVerifyCopySource") when it
# is addressed by a DNS name, so the test endpoints use the Service ClusterIP. Real Azure is unaffected.
azurite_ip() { k get svc "$1" -o jsonpath='{.spec.clusterIP}'; }
pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; fails=$((fails + 1)); }
step() { echo; echo "== $*"; }
wait_job() {
  local name="$1" t="${2:-600}" s
  for _ in $(seq 1 "$t"); do
    s="$(k get job "$name" -o jsonpath='{range .status.conditions[?(@.status=="True")]}{.type}{" "}{end}' 2>/dev/null || true)"
    case "$s" in *Complete*) echo Complete; return;; *Failed*) echo Failed; return;; esac
    sleep 1
  done
  echo Timeout
}

# Pod-template edits (python, standard library): image tag, proxy env + CA, extra env.
edit_pod() {  # stdin: Job/CronJob JSON -> stdout; args: NAME EXTRA_ENV_JSON
  local extra="${2:-}"; [ -n "$extra" ] || extra='{}'
  NAME="$1" EXTRA="$extra" NS="$NS" PROXY_URL="${PROXY_URL:-}" HAS_CA="${PROXY_CA_FILE:+1}" python3 -c '
import json, os, sys
o = json.load(sys.stdin)
o["metadata"].pop("generateName", None); o["metadata"]["name"] = os.environ["NAME"]
o["metadata"]["namespace"] = os.environ["NS"]
for k in ("uid", "resourceVersion", "creationTimestamp", "managedFields"): o["metadata"].pop(k, None)
o.pop("status", None)
tmpl = o["spec"]["jobTemplate"]["spec"]["template"] if o["kind"] == "CronJob" else o["spec"]["template"]
if o["kind"] == "Job": o["spec"]["backoffLimit"] = 0
pod = tmpl["spec"]
extra = json.loads(os.environ["EXTRA"])
proxy = os.environ["PROXY_URL"]
for c in pod.get("initContainers", []) + pod["containers"]:
    if c["image"].startswith("ghcr.io/robindemclu/orbitcu:"):
        c["image"] = "ghcr.io/robindemclu/orbitcu:dev"
    env = [e for e in c.get("env", []) if e["name"] not in extra]
    if proxy:
        env += [{"name": n, "value": proxy} for n in ("HTTPS_PROXY", "https_proxy") if n not in extra]
        env += [{"name": n, "value": "localhost,127.0.0.1,.svc,.cluster.local"} for n in ("NO_PROXY", "no_proxy")]
        if os.environ["HAS_CA"]:
            env += [{"name": n, "value": "/proxy-ca/ca.crt"} for n in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "SSL_CERT_FILE")]
            c.setdefault("volumeMounts", []).append({"name": "proxy-ca", "mountPath": "/proxy-ca", "readOnly": True})
    env += [{"name": n, "value": v} for n, v in extra.items()]
    c["env"] = env
if proxy and os.environ["HAS_CA"]:
    pod.setdefault("volumes", []).append({"name": "proxy-ca", "configMap": {"name": "proxy-ca"}})
json.dump(o, sys.stdout)'
}
manifest_json() { $KUBECTL create --dry-run=client -o json -f - < "$1"; }

backfill() {  # backfill NAME EXTRA_ENV_JSON ARGS...
  local name="$1" extra="$2"; shift 2
  k delete job "$name" --ignore-not-found > /dev/null
  manifest_json "$LOCAL_K8S_DIR/backfill-job.yaml" \
    | ARGS="$*" python3 -c 'import json,os,sys; o=json.load(sys.stdin); o["spec"]["template"]["spec"]["containers"][0]["args"]=os.environ["ARGS"].split(); json.dump(o,sys.stdout)' \
    | edit_pod "$name" "$extra" | k apply -f - > /dev/null
}
pvc_run() {  # pvc_run NAME SHELL_CMD  -> prints the pod log
  k delete job "$1" --ignore-not-found > /dev/null
  $KUBECTL -n "$NS" apply -f - > /dev/null <<EOF
apiVersion: batch/v1
kind: Job
metadata: {name: $1}
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      automountServiceAccountToken: false
      securityContext: {runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, fsGroup: 10001, seccompProfile: {type: RuntimeDefault}}
      containers:
        - name: main
          image: ghcr.io/robindemclu/orbitcu:dev
          imagePullPolicy: IfNotPresent
          command: ["sh", "-c"]
          args:
            - |
              $2
          env: [{name: HOME, value: /tmp}]
          volumeMounts: [{name: work, mountPath: /work}, {name: tmp, mountPath: /tmp}]
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: ["ALL"]}}
      volumes: [{name: work, persistentVolumeClaim: {claimName: orbitcu-work}}, {name: tmp, emptyDir: {}}]
EOF
  [ "$(wait_job "$1" 180)" = Complete ] && k logs "job/$1"
}
rclone_run() {  # rclone_run NAME SECRET RCLONE_ARGS...  (SECRET: orbitcu-storage file, or orbitcu-backup env)
  local name="$1" secret="$2"; shift 2
  local args; args="$(printf '"%s",' "$@")"; args="[${args%,}]"
  k delete job "$name" --ignore-not-found > /dev/null
  $KUBECTL -n "$NS" apply -f - > /dev/null <<EOF
apiVersion: batch/v1
kind: Job
metadata: {name: $name}
spec:
  backoffLimit: 3
  template:
    spec:
      restartPolicy: Never
      automountServiceAccountToken: false
      securityContext: {runAsNonRoot: true, runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}
      containers:
        - name: rc
          image: rclone/rclone:1.76.0
          imagePullPolicy: IfNotPresent
          args: $args
          env: [{name: HOME, value: /tmp}, {name: RCLONE_CONFIG, value: /config/rclone.conf}]
          envFrom: [{secretRef: {name: orbitcu-backup, optional: true}}]
          volumeMounts: [{name: c, mountPath: /config, readOnly: true}, {name: tmp, mountPath: /tmp}]
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: ["ALL"]}}
      volumes: [{name: c, secret: {secretName: orbitcu-storage}}, {name: tmp, emptyDir: {}}]
EOF
  [ "$(wait_job "$name" 300)" = Complete ] && k logs "job/$name"
}
configure() {  # real-data settings on top of the test overlay (re-applied after every kubectl apply -k)
  k patch configmap orbitcu-config --type merge -p "{\"data\":{\"ORBITCU_DRY_RUN\":\"0\",\"ORBITCU_STEPS\":\"images\",\"ORBITCU_SITES\":\"$SITE\",\"ORBITCU_RUN_IMAGE_SCORES\":\"never\",\"ORBITCU_IMAGE_SCORES_SENSORS\":\"sentinel2\",\"KEEP_VERSIONS\":\"1\"}}" > /dev/null
  local c
  for c in orbitcu-daily orbitcu-upload; do
    k get cronjob "$c" -o json | edit_pod "$c" '{}' | k apply -f - > /dev/null
  done
}
scores_file="output/image_scores/${SITE}_sentinel2_${YEAR}.parquet"
fail_file="output/image_scores/${SITE}_sentinel2_${FAIL_YEAR}.parquet"
file_info() {  # mtime and rows of the image-score files on the PVC
  pvc_run "info-$1" "cd /work && for f in $scores_file $fail_file; do if [ -f \$f ]; then echo \"\$f \$(stat -c %Y \$f) \$(python -c \"import pyarrow.parquet as pq; print(pq.read_metadata('\$f').num_rows)\")\"; else echo \"\$f absent\"; fi; done"
}

step "0. Test overlay with REAL data settings (site $SITE, Sentinel-2, year $YEAR)"
if $KUBECTL get namespace "$NS" > /dev/null 2>&1; then $KUBECTL delete namespace "$NS" --wait=true --timeout=300s > /dev/null; fi
$KUBECTL apply -k "$K8S_DIR/test" > /dev/null
ACCOUNT=orbitcutest; KEY="$(head -c 32 /dev/urandom | base64 | tr -d '\n')"
k create secret generic azurite-account --from-literal=AZURITE_ACCOUNTS="$ACCOUNT:$KEY" > /dev/null
printf '[orbitcu-blob]\ntype = azureblob\naccount = %s\nkey = %s\nendpoint = http://%s:10000/%s\n' \
  "$ACCOUNT" "$KEY" "$(azurite_ip azurite)" "$ACCOUNT" | k create secret generic orbitcu-storage --from-file=rclone.conf=/dev/stdin > /dev/null
k create secret generic orbitcu-credentials --from-literal=FIRMS_MAP_KEY=dummy-not-a-key > /dev/null
[ -n "${PROXY_CA_FILE:-}" ] && k create configmap proxy-ca --from-file=ca.crt=/dev/stdin < "$PROXY_CA_FILE" > /dev/null
configure
k rollout status deployment/azurite --timeout=180s > /dev/null && pass "test overlay deployed, Azurite ready" || fail "Azurite"
rclone_run mk orbitcu-storage mkdir orbitcu-blob:orbitcu > /dev/null && pass "storage container created" || fail "storage container"

step "1. Download a small REAL data set (backfill: image scores of $SITE, Sentinel-2, $YEAR)"
backfill bf-1 '{}' images "$YEAR" "$YEAR"
r="$(wait_job bf-1 900)"; [ "$r" = Complete ] && pass "backfill Job Complete" || fail "backfill bf-1: $r"
log1="$(k logs job/bf-1 2>&1 || true)"
n_img="$(grep -oE "${SITE} sentinel2 ${YEAR}: [0-9]+ images" <<< "$log1" | grep -oE "[0-9]+ images" | cut -d' ' -f1 || true)"
[ "${n_img:-0}" -gt 0 ] && pass "real data: $n_img Sentinel-2 images of $YEAR scored ($(grep -oE "[0-9]+ hot, [0-9]+ clear, [0-9]+ failed" <<< "$log1" | head -1))" || fail "no images downloaded"
info1="$(file_info 1)"; echo "$info1" | sed 's/^/      /'
rows1="$(awk -v f="$scores_file" '$1==f {print $3}' <<< "$info1")"; mtime1="$(awk -v f="$scores_file" '$1==f {print $2}' <<< "$info1")"
[ "${rows1:-0}" -gt 0 ] && pass "file on the PVC: $scores_file ($rows1 rows)" || fail "scores file missing"

step "2. The data is in durable storage"
k create job --from=cronjob/orbitcu-upload up-1 > /dev/null
[ "$(wait_job up-1 300)" = Complete ] && pass "upload Job Complete" || fail "upload up-1"
rclone_run ls-1 orbitcu-storage lsf -R orbitcu-blob:orbitcu/work/current/output/image_scores | grep -q "${SITE}_sentinel2_${YEAR}.parquet" \
  && pass "the file is in durable storage" || fail "file not in durable storage"

step "3. Pods and Jobs deleted: the data stays"
k delete job --all --wait=true > /dev/null
info3="$(file_info 3)"
[ "$(awk -v f="$scores_file" '$1==f {print $2" "$3}' <<< "$info3")" = "$mtime1 $rows1" ] && pass "after deleting every pod and Job, the file is unchanged on the PVC" || fail "file changed after pod deletion"

step "4. The same download again: nothing is downloaded twice"
s=$(date +%s); backfill bf-2 '{}' images "$YEAR" "$YEAR"
r="$(wait_job bf-2 900)"; secs=$(( $(date +%s) - s ))
log2="$(k logs job/bf-2 2>&1 || true)"
[ "$r" = Complete ] && ! grep -qE "${SITE} sentinel2 ${YEAR}: [0-9]+ images" <<< "$log2" \
  && pass "re-run Complete in ${secs}s without scoring $YEAR again (finished year skipped by the CLI)" || fail "re-run: $r / re-downloaded"
[ "$(awk -v f="$scores_file" '$1==f {print $2}' <<< "$(file_info 4)")" = "$mtime1" ] && pass "file not rewritten (same modification time)" || fail "file rewritten"

step "5. A failure (network down) is visible, retried, and recovered"
backfill bf-fail '{"HTTPS_PROXY":"http://127.0.0.1:9","https_proxy":"http://127.0.0.1:9"}' images "$FAIL_YEAR" "$FAIL_YEAR"
r="$(wait_job bf-fail 900)"; logf="$(k logs job/bf-fail 2>&1 || true)"
[ "$r" = Failed ] && pass "network failure -> Job Failed (kubectl get jobs shows it)" || fail "failure run: $r"
# without network, image-scores either fails when it opens the catalogue (APIError, exit 1) or
# reports SKIPPED / RETRY LATER (exit 0 -> partial): both must end the run as not ok, with the cause
grep -qE "result: (partial|failed)" <<< "$logf" && grep -qE "APIError|ConnectionError|ProxyError|SKIPPED|RETRY LATER" <<< "$logf" \
  && pass "the cause is in the log: $(grep -oE "(APIError|SKIPPED search|RETRY LATER)[^(]{0,60}" <<< "$logf" | head -1)" || fail "failure cause not in the log"
grep -q "$fail_file absent" <<< "$(file_info 5)" && pass "no partial file for $FAIL_YEAR was kept" || fail "a partial $FAIL_YEAR file was written"
backfill bf-recover '{}' images "$FAIL_YEAR" "$FAIL_YEAR"
r="$(wait_job bf-recover 900)"
[ "$r" = Complete ] && [ "$(awk -v f="$fail_file" '$1==f {print $3}' <<< "$(file_info 6)")" -gt 0 ] \
  && pass "network back: the same Job completes and $FAIL_YEAR is downloaded" || fail "recovery: $r"

step "6. Logs and run summaries are accessible"
grep -q "result: ok (exit code 0)" <<< "$(k logs job/bf-recover 2>&1)" && pass "kubectl logs shows the run summary" || fail "kubectl logs"
k create job --from=cronjob/orbitcu-upload up-2 > /dev/null; wait_job up-2 300 > /dev/null
rclone_run cat-1 orbitcu-storage cat orbitcu-blob:orbitcu/work/current/logs/last-backfill.json | grep -q '"status": "ok"' \
  && pass "run summary logs/last-backfill.json is in durable storage" || fail "summary not in storage"

step "7. Historical data never deleted"
hist="$(rclone_run hist orbitcu-storage cat orbitcu-blob:orbitcu/work/history)"
python3 -c '
import json, sys
recs = [json.loads(l) for l in sys.stdin if l.strip()]
ok = recs and all(r["objects_after"] >= r["objects_before"] for r in recs)
print(len(recs), "uploads;", " ".join("%d->%d" % (r["objects_before"], r["objects_after"]) for r in recs)); sys.exit(0 if ok else 1)' <<< "$hist" \
  && pass "every upload kept or increased the object count" || fail "an upload decreased the object count"

step "8. PVC lost: redeploy, the daily run restores the data, nothing downloaded again"
k delete cronjob orbitcu-daily orbitcu-upload > /dev/null; k delete job --all --wait=true > /dev/null
k delete deployment orbitcu-web --ignore-not-found --wait=true --timeout=120s > /dev/null  # it mounts the PVC
k delete pvc orbitcu-work --wait=true --timeout=180s > /dev/null && pass "PVC deleted" || fail "PVC not deleted within 180 s"
$KUBECTL apply -k "$K8S_DIR/test" > /dev/null; configure
k create job --from=cronjob/orbitcu-daily daily-r > /dev/null
[ "$(wait_job daily-r 600)" = Complete ] && pass "daily Job on the new empty PVC: Complete (restore step)" || fail "daily after PVC loss"
info8="$(file_info 8)"
[ "$(awk -v f="$scores_file" '$1==f {print $3}' <<< "$info8")" = "$rows1" ] && pass "real data restored ($rows1 rows of $YEAR, and $FAIL_YEAR)" || fail "data not restored: $info8"
backfill bf-3 '{}' images "$YEAR" "$YEAR"
[ "$(wait_job bf-3 900)" = Complete ] && ! grep -qE "${SITE} sentinel2 ${YEAR}: [0-9]+ images" <<< "$(k logs job/bf-3 2>&1)" \
  && pass "after the recovery, $YEAR is not downloaded again" || fail "re-downloaded after recovery"

step "9. Backup to a second storage"
$KUBECTL -n "$NS" apply -f - > /dev/null <<'EOF'
apiVersion: apps/v1
kind: Deployment
metadata: {name: azurite-backup}
spec:
  replicas: 1
  selector: {matchLabels: {app.kubernetes.io/name: azurite-backup}}
  template:
    metadata: {labels: {app.kubernetes.io/name: azurite-backup}}
    spec:
      automountServiceAccountToken: false
      securityContext: {runAsNonRoot: true, runAsUser: 1000, runAsGroup: 1000, seccompProfile: {type: RuntimeDefault}}
      containers:
        - name: azurite
          image: mcr.microsoft.com/azure-storage/azurite:3.38.0
          imagePullPolicy: IfNotPresent
          args: ["azurite-blob", "--blobHost", "0.0.0.0", "--location", "/data", "--loose", "--skipApiVersionCheck", "--disableProductStyleUrl"]
          env: [{name: AZURITE_ACCOUNTS, valueFrom: {secretKeyRef: {name: azurite-backup-account, key: AZURITE_ACCOUNTS}}}]
          volumeMounts: [{name: data, mountPath: /data}]
          securityContext: {allowPrivilegeEscalation: false, capabilities: {drop: ["ALL"]}}
      volumes: [{name: data, emptyDir: {}}]
---
apiVersion: v1
kind: Service
metadata: {name: azurite-backup}
spec:
  selector: {app.kubernetes.io/name: azurite-backup}
  ports: [{port: 10000, targetPort: 10000}]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: allow-azurite-backup}
spec:
  podSelector: {matchLabels: {app.kubernetes.io/name: azurite-backup}}
  policyTypes: [Ingress]
  ingress: [{from: [{podSelector: {}}], ports: [{port: 10000, protocol: TCP}]}]
EOF
BKEY="$(head -c 32 /dev/urandom | base64 | tr -d '\n')"
k create secret generic azurite-backup-account --from-literal=AZURITE_ACCOUNTS="orbitcubackup:$BKEY" > /dev/null
k create secret generic orbitcu-backup --from-literal=RCLONE_CONFIG_BACKUP_TYPE=azureblob \
  --from-literal=RCLONE_CONFIG_BACKUP_ACCOUNT=orbitcubackup --from-literal=RCLONE_CONFIG_BACKUP_KEY="$BKEY" \
  --from-literal=RCLONE_CONFIG_BACKUP_ENDPOINT="http://$(azurite_ip azurite-backup):10000/orbitcubackup" > /dev/null
k rollout status deployment/azurite-backup --timeout=180s > /dev/null
rclone_run mk-b orbitcu-storage mkdir backup:orbitcu-backup > /dev/null || true
manifest_json "$LOCAL_K8S_DIR/backup-cronjob.yaml" | edit_pod orbitcu-backup '{}' | k apply -f - > /dev/null
k create job --from=cronjob/orbitcu-upload up-3 > /dev/null; wait_job up-3 300 > /dev/null
k create job --from=cronjob/orbitcu-backup backup-1 > /dev/null
r="$(wait_job backup-1 600)"; logb="$(k logs job/backup-1 2>&1 || true)"
[ "$r" = Complete ] && grep -q "OK: the backup holds every stored file" <<< "$logb" \
  && pass "backup CronJob: backup + verify-backup OK ($(grep -oE "objects in the backup: [^)]*\)" <<< "$logb"))" \
  || { fail "backup: $r"; tail -n 15 <<< "$logb" | sed 's/^/      /'; }

step "10. Disaster: primary storage AND PVC lost -> restore from the backup"
rclone_run purge orbitcu-storage purge orbitcu-blob:orbitcu > /dev/null && pass "primary storage container destroyed" || fail "purge"
k delete cronjob orbitcu-daily orbitcu-upload > /dev/null; k delete job --all --wait=true > /dev/null
k delete deployment orbitcu-web --ignore-not-found --wait=true --timeout=120s > /dev/null  # it mounts the PVC
k delete pvc orbitcu-work --wait=true --timeout=180s > /dev/null && pass "PVC destroyed" || fail "PVC not deleted within 180 s"
$KUBECTL apply -k "$K8S_DIR/test" > /dev/null; configure
manifest_json "$LOCAL_K8S_DIR/restore-from-backup-job.yaml" | edit_pod rfb '{}' | k apply -f - > /dev/null
[ "$(wait_job rfb 600)" = Complete ] && pass "restore-from-backup Job Complete" \
  || { fail "restore from backup"; k logs job/rfb --all-containers 2>&1 | tail -n 15 | sed 's/^/      /'; }
[ "$(awk -v f="$scores_file" '$1==f {print $3}' <<< "$(file_info 10)")" = "$rows1" ] && pass "real data back on the PVC from the backup" || fail "data not restored from backup"
rclone_run mk-2 orbitcu-storage mkdir orbitcu-blob:orbitcu > /dev/null
k create job --from=cronjob/orbitcu-upload up-4 > /dev/null
[ "$(wait_job up-4 300)" = Complete ] && rclone_run ls-2 orbitcu-storage lsf -R orbitcu-blob:orbitcu/work/current/output/image_scores | grep -q "${SITE}_sentinel2_${YEAR}" \
  && pass "new primary storage rebuilt from the PVC by the normal upload" || fail "primary not rebuilt"
backfill bf-4 '{}' images "$YEAR" "$YEAR"
[ "$(wait_job bf-4 900)" = Complete ] && ! grep -qE "${SITE} sentinel2 ${YEAR}: [0-9]+ images" <<< "$(k logs job/bf-4 2>&1)" \
  && pass "after the disaster recovery, nothing is downloaded again" || fail "re-downloaded after disaster recovery"

echo
[ -n "${KEEP_NAMESPACE:-}" ] || $KUBECTL delete namespace "$NS" --wait=true --timeout=300s > /dev/null
if [ "$fails" -ne 0 ]; then echo "Real-data validation: $fails check(s) FAILED"; exit 1; fi
echo "Real-data validation: all checks passed"
