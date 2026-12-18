#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export MQTT_PORT=28883 DASHBOARD_PORT=28000
stack() {
    docker compose -p phoqpi -f docker-compose.yml -f compose.lab.yml \
        -f lab/compose.arm64.yml --profile demo "$@"
}
check() {
    python3 - <<'PY'
import json
from urllib.request import build_opener, ProxyHandler
from time import sleep
api = build_opener(ProxyHandler({}))
for _ in range(30):
    try:
        with api.open("http://127.0.0.1:28000/api/runs", timeout=2) as res:
            json.load(res)
        print("Dashboard and recorder API ready. Verify MQTT and status probes with a short trial.")
        break
    except (OSError, ValueError):
        sleep(1)
else:
    raise SystemExit("API unavailable. Use sh lab/receiver.sh status")
PY
}
case "${1:-}" in
    start)
        case "$(uname -m)" in aarch64|arm64) ;; *) echo "ARM64 Linux required"; exit 1 ;; esac
        sha256sum -c SHA256SUMS
        docker compose version
        stack config -q
        if [ -n "$(stack ps -aq)" ]; then
            echo "Existing phoqpi containers. Check status and ownership first."
            exit 1
        fi
        while read -r tag expected; do
            current=$(docker image inspect "$tag" --format '{{.Id}}' 2>/dev/null || true)
            if [ -n "$current" ] && [ "$current" != "$expected" ]; then
                echo "Conflicting image tag $tag"; exit 1
            fi
        done < images.txt
        docker load -i images.tar
        while read -r tag expected; do
            test "$(docker image inspect "$tag" --format '{{.Id}}')" = "$expected"
        done < images.txt
        stack up -d --no-build --pull never
        check ;;
    status) stack ps -a; check ;;
    stop) stack down ;;
    *) echo "Use start, status or stop"; exit 2 ;;
esac
