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
verify_image() {
    # Docker's classic store can return the config ID where the build host
    # returned a manifest ID. Derive the former from the checked archive.
    [ "$2" = "$3" ] && return 0
    python3 - "$1" "$3" <<'PY'
import hashlib
import json
import sys
import tarfile

tag, observed = sys.argv[1:]
with tarfile.open("images.tar") as archive:
    manifest = json.load(archive.extractfile("manifest.json"))
    entry, = [item for item in manifest if tag in (item.get("RepoTags") or [])]
    data = archive.extractfile(entry["Config"]).read()
    cfg = json.loads(data)
    if (cfg.get("architecture"), cfg.get("os")) != ("arm64", "linux"):
        raise SystemExit("Incorrect platform for " + tag)
    if observed != "sha256:" + hashlib.sha256(data).hexdigest():
        raise SystemExit("Image ID mismatch for " + tag)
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
            if [ -n "$current" ]; then
                verify_image "$tag" "$expected" "$current"
            fi
        done < images.txt
        docker load -i images.tar
        while read -r tag expected; do
            current=$(docker image inspect "$tag" --format '{{.Id}}')
            verify_image "$tag" "$expected" "$current"
        done < images.txt
        stack up -d --no-build --pull never
        check ;;
    status) stack ps -a; check ;;
    stop) stack down ;;
    *) echo "Use start, status or stop"; exit 2 ;;
esac
