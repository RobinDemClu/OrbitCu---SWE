#!/usr/bin/env bash
# End-to-end test of the OrbitCu Kubernetes manifests on a real (local) cluster:
# the production base + the test overlay (Azurite as storage, pipeline in dry-run mode).
#
#   kind create cluster --name orbitcu-test
#   docker build -t ghcr.io/robindemclu/orbitcu:dev .
#   kind load docker-image ghcr.io/robindemclu/orbitcu:dev --name orbitcu-test
#   bash infra/kubernetes/test/test_cluster.sh
#
# Settings: KUBECTL (default: kubectl), K8S_DIR (folder holding base/ and test/, as seen
# by kubectl; default: this repository's infra/kubernetes). No real key, no cloud account.
# Everything runs in the namespace "orbitcu-test" (never "orbitcu", so a real deployment
# on the same cluster is not touched). It is deleted at the end (KEEP_NAMESPACE=1 keeps it).
set -Eeuo pipefail

KUBECTL="${KUBECTL:-kubectl}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
K8S_DIR="${K8S_DIR:-$(dirname "$HERE")}"
NS=orbitcu-test
fails=0
k() { $KUBECTL -n "$NS" "$@"; }
# The Azure Blob emulator (Azurite) rejects server-side copies ("CannotVerifyCopySource") when it
# is addressed by a DNS name, so the test endpoints use the Service ClusterIP. Real Azure is unaffected.
azurite_ip() { k get svc "$1" -o jsonpath='{.spec.clusterIP}'; }
pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; fails=$((fails + 1)); }
step() { echo; echo "== $*"; }

wait_job() {  # wait_job NAME TIMEOUT_S -> prints Complete / Failed / Timeout
  local name="$1" t="${2:-300}" s
  for _ in $(seq 1 "$t"); do
    s="$(k get job "$name" -o jsonpath='{range .status.conditions[?(@.status=="True")]}{.type}{" "}{end}' 2>/dev/null || true)"
    case "$s" in *Complete*) echo Complete; return;; *Failed*) echo Failed; return;; esac
    sleep 1
  done
  echo Timeout
}
run_job() {  # run_job NAME YAML_FRAGMENT_FOR_CONTAINER (one-off Job on the PVC, restricted-compliant)
  local name="$1" cmd="$2"
  $KUBECTL -n "$NS" apply -f - > /dev/null <<EOF
apiVersion: batch/v1
kind: Job
metadata: {name: $name}
spec:
  backoffLimit: 0
  ttlSecondsAfterFinished: 600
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
              $cmd
          env: [{name: HOME, value: /tmp}]
          volumeMounts: [{name: work, mountPath: /work}, {name: tmp, mountPath: /tmp}]
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: ["ALL"]}}
      volumes:
        - {name: work, persistentVolumeClaim: {claimName: orbitcu-work}}
        - {name: tmp, emptyDir: {}}
EOF
}
work_files() {  # list of files on the PVC
  k delete job list-work --ignore-not-found > /dev/null
  run_job list-work "cd /work && find . -type f ! -path './logs/*' | sort"
  [ "$(wait_job list-work 120)" = Complete ] && k logs job/list-work
}

step "0. Deployment of the test overlay and throw-away secrets"
if $KUBECTL get namespace "$NS" > /dev/null 2>&1; then
  echo "removing the namespace $NS left by an earlier run"
  $KUBECTL delete namespace "$NS" --wait=true --timeout=300s > /dev/null
fi
$KUBECTL apply -k "$K8S_DIR/test" > /dev/null && pass "kubectl apply -k test overlay (namespace $NS)"
[ "$($KUBECTL get namespace "$NS" -o jsonpath='{.metadata.labels.pod-security\.kubernetes\.io/enforce}')" = restricted ] \
  && pass "namespace enforces Pod Security 'restricted'" || fail "Pod Security label"
ACCOUNT=orbitcutest
KEY="$(head -c 32 /dev/urandom | base64 | tr -d '\n')"
k create secret generic azurite-account --from-literal=AZURITE_ACCOUNTS="$ACCOUNT:$KEY" > /dev/null
printf '[orbitcu-blob]\ntype = azureblob\naccount = %s\nkey = %s\nendpoint = http://%s:10000/%s\n' \
  "$ACCOUNT" "$KEY" "$(azurite_ip azurite)" "$ACCOUNT" | k create secret generic orbitcu-storage --from-file=rclone.conf=/dev/stdin > /dev/null
k create secret generic orbitcu-credentials --from-literal=FIRMS_MAP_KEY=dummy-not-a-key --from-literal=CDSAPI_KEY=dummy-not-a-key > /dev/null
k rollout status deployment/azurite --timeout=180s > /dev/null && pass "Azurite running under Pod Security 'restricted'" || fail "Azurite not ready"
[ "$(k get cronjob orbitcu-daily -o jsonpath='{.spec.concurrencyPolicy} {.spec.schedule} {.spec.timeZone}')" = "Forbid 30 6 * * * Etc/UTC" ] \
  && pass "orbitcu-daily: Forbid, 30 6 * * *, Etc/UTC" || fail "orbitcu-daily schedule/concurrency"
[ "$(k get cronjob orbitcu-upload -o jsonpath='{.spec.concurrencyPolicy} {.spec.schedule} {.spec.timeZone}')" = "Forbid 0 12 * * * Etc/UTC" ] \
  && pass "orbitcu-upload: Forbid, 0 12 * * *, Etc/UTC" || fail "orbitcu-upload schedule/concurrency"
# the storage container must exist before the first restore (the report, section Deployment)
k delete job mkcontainer --ignore-not-found > /dev/null
$KUBECTL -n "$NS" apply -f - > /dev/null <<'EOF'
apiVersion: batch/v1
kind: Job
metadata: {name: mkcontainer}
spec:
  backoffLimit: 5
  template:
    spec:
      restartPolicy: Never
      automountServiceAccountToken: false
      securityContext: {runAsNonRoot: true, runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}
      containers:
        - name: mk
          image: rclone/rclone:1.76.0
          imagePullPolicy: IfNotPresent
          args: ["--config", "/config/rclone.conf", "mkdir", "orbitcu-blob:orbitcu"]
          env: [{name: HOME, value: /tmp}]
          volumeMounts: [{name: c, mountPath: /config, readOnly: true}, {name: tmp, mountPath: /tmp}]
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: ["ALL"]}}
      volumes: [{name: c, secret: {secretName: orbitcu-storage}}, {name: tmp, emptyDir: {}}]
EOF
[ "$(wait_job mkcontainer 180)" = Complete ] && pass "storage container created" || fail "storage container"

step "1. First daily run (empty storage, empty PVC)"
k create job --from=cronjob/orbitcu-daily daily-1 > /dev/null
r="$(wait_job daily-1 300)"; [ "$r" = Complete ] && pass "Job daily-1 Complete (tools, restore, pipeline)" || fail "daily-1: $r"
logs="$(k logs job/daily-1 -c pipeline 2>&1 || true)"
grep -q "step firms: orbitcu statusmap" <<< "$logs" && grep -q "step s5p: orbitcu s5p-batch" <<< "$logs" \
  && grep -q "result: ok (exit code 0)" <<< "$logs" \
  && pass "pipeline logs readable with kubectl logs (dry run: steps listed, run summary)" || fail "pipeline logs"
k logs job/daily-1 -c restore 2>&1 | grep -q "restore orbitcu-blob:orbitcu/work/current" && pass "restore step ran" || fail "restore logs"
pod="$(k get pods -l job-name=daily-1 -o jsonpath='{.items[0].metadata.name}')"
[ "$(k get pod "$pod" -o jsonpath='{.spec.securityContext.runAsUser}')" = "10001" ] && pass "pod runs as UID 10001, admitted by Pod Security 'restricted'" || fail "pod security"

k delete job show-summary --ignore-not-found > /dev/null
# The step list depends on the date (firms-refresh on days 1-5 of a month, image scores on Mondays):
# check the steps that always exist, and that every step is ok or skipped (not due today).
run_job show-summary "python -c \"import json; s=json.load(open('/work/logs/last-daily.json')); st={x['name']: x['status'] for x in s['steps']}; print('SUMMARY', s['status'], s['dry_run'], all(k in st for k in ('firms','s5p','images')), all(v in ('ok','skipped') for v in st.values()), len(s['not_automated']))\""
[ "$(wait_job show-summary 120)" = Complete ] && k logs job/show-summary | grep -q "SUMMARY ok True True True 2" \
  && pass "run summary logs/last-daily.json on the PVC: status ok, steps firms + s5p + images (ok or not due today), 2 documented placeholders" || fail "run summary on the PVC"

step "1a. Results page served by orbitcu-web"
k rollout status deployment/orbitcu-web --timeout=180s > /dev/null && pass "Deployment orbitcu-web ready (orbitcu serve, read-only volume)" || fail "orbitcu-web not ready"
k delete job web-check --ignore-not-found > /dev/null
run_job web-check "python -c \"import urllib.request; print('WEB', urllib.request.urlopen('http://orbitcu-web/healthz', timeout=10).read().decode().strip())\""
[ "$(wait_job web-check 120)" = Complete ] && k logs job/web-check | grep -q "WEB ok" \
  && pass "results page answers through the Service (http://orbitcu-web/)" || fail "results page Service"

step "1b. The run lock works across pods"
k delete job hold-lock --ignore-not-found > /dev/null
run_job hold-lock "cd /work && mkdir .orbitcu.lock && printf 'run_id=OTHER\\nkind=backfill\\nstarted_epoch=%s\\n' \$(date +%s) > .orbitcu.lock/owner && date +%s > .orbitcu.lock/heartbeat"
[ "$(wait_job hold-lock 120)" = Complete ] || fail "could not create the test lock"
k create job --from=cronjob/orbitcu-daily daily-locked > /dev/null
r="$(wait_job daily-locked 300)"
[ "$r" = Failed ] && k logs job/daily-locked -c pipeline 2>&1 | grep -q "ANOTHER RUN IS ACTIVE" \
  && pass "a lock held by another pod: daily Job does not start the pipeline (exit 75, Failed, reason in logs)" || fail "lock across pods: $r"
# podFailurePolicy: exit 75 (and 3) fails the Job at once, without the backoffLimit retries
reason="$(k get job daily-locked -o jsonpath='{.status.conditions[?(@.type=="Failed")].reason}')"
pods="$(k get pods -l job-name=daily-locked --no-headers 2>/dev/null | wc -l | tr -d ' ')"
[ "$reason" = PodFailurePolicy ] && [ "$pods" = 1 ] \
  && pass "exit 75 is not retried (1 pod, Job Failed by podFailurePolicy)" || fail "exit 75 retried or wrong reason: reason=$reason pods=$pods"
k delete job remove-lock --ignore-not-found > /dev/null
run_job remove-lock "rm -rf /work/.orbitcu.lock"
[ "$(wait_job remove-lock 120)" = Complete ] || fail "could not remove the test lock"

step "2. Data produced on the PVC, then the upload CronJob"
run_job seed "cd /work && orbitcu statusmap --no-download --start 2026-10 --end 2026-10 > /dev/null && mkdir -p cache/firms_hist/PL-GLOGOW && python -c \"import pandas as pd; pd.DataFrame({'a': [1]}).to_parquet('cache/firms_hist/PL-GLOGOW/2026-10.parquet')\" && head -c 100 cache/firms_hist/PL-GLOGOW/2026-10.parquet > cache/firms_hist/PL-GLOGOW/2026-09.parquet"
[ "$(wait_job seed 180)" = Complete ] && pass "seed: status map + 1 good and 1 truncated Parquet on the PVC" || fail "seed job"
k create job --from=cronjob/orbitcu-upload upload-1 > /dev/null
r="$(wait_job upload-1 300)"; [ "$r" = Complete ] && pass "Job upload-1 Complete (check, upload)" || fail "upload-1: $r"
k logs job/upload-1 -c check 2>&1 | grep -q "DAMAGED    cache/firms_hist/PL-GLOGOW/2026-09.parquet" && pass "check step flags the truncated file" || fail "check step"
k logs job/upload-1 -c upload 2>&1 | grep -Eq "objects in current copy: before 0, after [1-9]" && pass "upload step copied the data" || fail "upload step"

step "2b. The upload waits while a pipeline run holds the lock"
k delete job hold-lock --ignore-not-found > /dev/null
run_job hold-lock "cd /work && mkdir .orbitcu.lock && printf 'run_id=OTHER\\nkind=backfill\\nstarted_epoch=%s\\n' \$(date +%s) > .orbitcu.lock/owner && date +%s > .orbitcu.lock/heartbeat"
[ "$(wait_job hold-lock 120)" = Complete ] || fail "could not create the test lock"
k create job --from=cronjob/orbitcu-upload upload-locked > /dev/null
r="$(wait_job upload-locked 45)"
[ "$r" = Timeout ] && k logs job/upload-locked -c check 2>&1 | grep -q "WAITING: a pipeline run holds" \
  && pass "upload waits while another run holds the lock (nothing uploaded half-written)" || fail "upload did not wait for the lock: $r"
k delete job remove-lock --ignore-not-found > /dev/null
run_job remove-lock "rm -rf /work/.orbitcu.lock"
[ "$(wait_job remove-lock 120)" = Complete ] || fail "could not remove the test lock"
r="$(wait_job upload-locked 180)"; [ "$r" = Complete ] && pass "lock released: the waiting upload completes" || fail "upload after the lock: $r"

step "3. Lose the PVC (node / volume lost), redeploy, daily run restores it"
before="$(work_files | grep -v 2026-09 || true)"
k delete cronjob orbitcu-daily orbitcu-upload > /dev/null
k delete job --all > /dev/null
# orbitcu-web mounts the PVC: remove it first, otherwise the PVC stays Terminating (pvc-protection).
k delete deployment orbitcu-web --wait=true --timeout=120s > /dev/null || fail "could not remove orbitcu-web"
k wait --for=delete pod -l app.kubernetes.io/name=orbitcu-web --timeout=120s > /dev/null 2>&1 || true
k delete pvc orbitcu-work --wait=true --timeout=180s > /dev/null && pass "PVC deleted" || fail "PVC not deleted within 180 s"
$KUBECTL apply -k "$K8S_DIR/test" > /dev/null
k create job --from=cronjob/orbitcu-daily daily-2 > /dev/null
r="$(wait_job daily-2 300)"; [ "$r" = Complete ] && pass "Job daily-2 Complete on a new, empty PVC" || fail "daily-2: $r"
k rollout status deployment/orbitcu-web --timeout=180s > /dev/null && pass "orbitcu-web back on the new PVC" || fail "orbitcu-web not ready after redeploy"
after="$(work_files | grep -v 2026-09 || true)"
[ -n "$before" ] && [ "$before" = "$after" ] && pass "all good files restored: $(echo "$after" | tr '\n' ' ')" || fail "restored files differ: [$before] vs [$after]"
work_files | grep -q 2026-09 && fail "the damaged file came back" || pass "the damaged file was never stored, so not restored"

step "4. A failure is visible as a Failed Job"
k create secret generic orbitcu-storage-bad --from-literal=rclone.conf="$(printf '[orbitcu-blob]\ntype = azureblob\naccount = %s\nkey = %s\nendpoint = http://%s:10000/%s\n' "$ACCOUNT" "$(head -c 32 /dev/urandom | base64)" "$(azurite_ip azurite)" "$ACCOUNT")" > /dev/null
k get cronjob orbitcu-daily -o json | sed 's/"secretName": "orbitcu-storage"/"secretName": "orbitcu-storage-bad"/; s/"backoffLimit": 2/"backoffLimit": 0/' \
  | sed 's/"name": "orbitcu-daily"/"name": "orbitcu-daily-badkey"/' | grep -v '"uid"\|"resourceVersion"\|"creationTimestamp"' | $KUBECTL -n "$NS" apply -f - > /dev/null
k create job --from=cronjob/orbitcu-daily-badkey daily-bad > /dev/null
r="$(wait_job daily-bad 300)"; [ "$r" = Failed ] && pass "wrong storage key -> Job Failed (kubectl get jobs shows it)" || fail "bad key: $r"
k logs job/daily-bad -c restore 2>&1 | grep -qiE "error|403|authoriz" && pass "the cause is in the restore container's log" || fail "failure cause not in logs"
k delete cronjob orbitcu-daily-badkey > /dev/null

echo
[ -n "${KEEP_NAMESPACE:-}" ] || $KUBECTL delete namespace "$NS" --wait=true --timeout=300s > /dev/null
if [ "$fails" -ne 0 ]; then echo "Cluster test: $fails check(s) FAILED"; exit 1; fi
echo "Cluster test: all checks passed"
