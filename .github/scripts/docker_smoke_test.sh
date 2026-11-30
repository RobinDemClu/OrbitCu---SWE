#!/usr/bin/env bash
# Smoke tests of a built OrbitCu image (no network, no real keys).
# Used by .github/workflows/ci.yml; can be run locally after `docker build`:
#   bash .github/scripts/docker_smoke_test.sh orbitcu:dev
# Set RUN_PYTEST_IN_IMAGE=0 to skip the test-suite step (it downloads pytest).
set -Eeuo pipefail

IMAGE="${1:?usage: docker_smoke_test.sh IMAGE}"
COMMANDS=(firms optical s5p s5p-batch era5 statusmap sitemap image-scores so2-copper)
fail=0
pass() { echo "PASS  $*"; }
bad()  { echo "FAIL  $*"; fail=1; }

# 1. Default command prints the CLI help
if docker run --rm "$IMAGE" | grep -q "usage: orbitcu"; then pass "default CMD prints help"; else bad "default CMD"; fi

# 2. Every command answers -h (catches missing system libraries such as libexpat)
for c in "${COMMANDS[@]}"; do
  if docker run --rm "$IMAGE" "$c" -h > /dev/null 2>&1; then pass "orbitcu $c -h"; else bad "orbitcu $c -h"; fi
done

# 3. Non-root user
uid="$(docker run --rm --entrypoint id "$IMAGE" -u)"
if [ "$uid" = "10001" ]; then pass "runs as UID 10001"; else bad "runs as UID $uid (expected 10001)"; fi

# 4. Registry found through the editable install (sites.REPO_ROOT)
if docker run --rm --entrypoint python "$IMAGE" -c \
   "from orbitcu.sites import load_sites, REPO_ROOT; n=len(load_sites()); print(n, REPO_ROOT); assert n > 0 and str(REPO_ROOT) == '/app'"; then
  pass "registry loaded from /app/data/registry"
else
  bad "registry not found"
fi

# 5. Missing key is reported with a non-zero exit code
rc=0; docker run --rm "$IMAGE" firms --sites PL-GLOGOW --start 2026-10-01 --end 2026-10-02 > /dev/null 2>&1 || rc=$?
if [ "$rc" -ne 0 ]; then pass "missing FIRMS_MAP_KEY -> exit $rc"; else bad "missing FIRMS_MAP_KEY returned 0"; fi

# 6. tini is PID 1 and SIGTERM stops a running command cleanly (exit 143, not 137).
#    The command retries against an unreachable network, so it is still running when stopped.
name="orbitcu-smoke-$$"
docker run -d --name "$name" --network none -e FIRMS_MAP_KEY=dummy-not-a-key "$IMAGE" \
  firms --sites PL-GLOGOW --start 2026-10-01 --end 2026-10-02 > /dev/null
sleep 5
# first process listed = the container's PID 1 (docker top needs the pid column)
pid1="$(docker top "$name" -o pid,args | awk 'NR == 2 { $1 = ""; sub(/^ /, ""); print }' || true)"
case "$pid1" in /usr/bin/tini*) pass "PID 1 is tini";; *) bad "PID 1 is '$pid1'";; esac
docker stop -t 20 "$name" > /dev/null
code="$(docker inspect -f '{{.State.ExitCode}}' "$name")"
docker rm "$name" > /dev/null
if [ "$code" = "143" ]; then pass "SIGTERM -> exit 143"; else bad "SIGTERM -> exit $code (expected 143)"; fi

# 7. Works with a read-only root filesystem and a writable /work volume
work="$(mktemp -d)"; chmod 777 "$work"
if docker run --rm --read-only --tmpfs /tmp -v "$work:/work" "$IMAGE" \
     statusmap --no-download --start 2026-09 --end 2026-10 > /dev/null 2>&1 \
   && [ -s "$work/output/status_map.html" ]; then
  pass "read-only root filesystem, output written to /work"
else
  bad "read-only root filesystem / /work output"
fi
rm -rf "$work" 2> /dev/null || true

# 8. No satellite data or local secrets inside the image
found="$(docker run --rm --entrypoint sh "$IMAGE" -c \
  'find /app /work /home -xdev \( -name "*.tif" -o -name "*.nc" -o -name "*.parquet" -o -name ".env" -o -name ".env.*" -o -name rclone.conf \) 2>/dev/null' || true)"
if [ -z "$found" ]; then pass "no data or secret files in /app, /work, /home"; else bad "unexpected files: $found"; fi

# 8b. No credential baked into the image: no KEY/TOKEN/SECRET/PASSWORD variable, no such value in
#     the layer history (GPG_KEY is the base image's public Python release-signing key)
envs="$(docker image inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$IMAGE" | cut -d= -f1 | grep -iE 'key|token|secret|passw' | grep -vx GPG_KEY || true)"
hist="$(docker history --no-trunc --format '{{.CreatedBy}}' "$IMAGE" | grep -iE '(key|token|secret|passw)[a-z_]*=' | grep -v 'GPG_KEY=' || true)"
if [ -z "$envs" ] && [ -z "$hist" ]; then pass "no credential in the image environment or layer history"; else bad "credential-like settings in the image: $envs $hist"; fi

# 9. Test suite against the image's pinned dependency versions (pytest in a throwaway container)
if [ "${RUN_PYTEST_IN_IMAGE:-1}" = "1" ]; then
  if docker run --rm -u 0 -v "$PWD/tests:/app/tests:ro" --entrypoint sh "$IMAGE" -c \
       "pip install -q pytest && cd /app && python -m pytest -q -p no:cacheprovider"; then
    pass "pytest inside the image"
  else
    bad "pytest inside the image"
  fi
fi

if [ "$fail" -ne 0 ]; then echo "Smoke tests FAILED"; exit 1; fi
echo "All smoke tests passed"
