#!/bin/sh
# Run as the normal Pi B user, from the project root. Only the disposable container is targeted.
set -eu
dest="${1:?supply a NEW output directory}"
network="${2:-phoqpi_default}"
name="phoqus-probe-check-$$"
test ! -e "$dest" || { echo "Use a fresh output directory" >&2; exit 1; }
# The image contains the recorder with the dashboard user. Docker supervises the wrapper.
# Signal only its child, so exit 137 is an actual process failure, not a Docker stop request.
id="$(docker run -d --name "$name" --network "$network" --restart on-failure:3 \
    -e MQTT_HOST=mqtt -e QKD_MOCK_URL=http://qkd-mock:8000 \
    -e RECORDER_DB=/var/lib/edge-recorder/test.db \
    -p 127.0.0.1:38082:8000 phoqpi-demo:latest sh -c \
    'uvicorn dashboard.recorder:app --host 0.0.0.0 --port 8000 & pid=$!; echo "$pid" >/tmp/worker; wait "$pid"')"
cleanup() { docker rm -f "$id" >/dev/null; }
trap cleanup EXIT
trap 'exit 1' INT TERM
ready() {
    for delay in $(seq 1 100); do
        if curl -fsS --max-time 1 http://127.0.0.1:38082/runs >/dev/null 2>&1; then return 0; fi
        sleep .2
    done
    return 1
}
ready
python3 -m lab.recorder_checks "$dest"
start="$(date +%s%N)"
docker exec "$id" sh -ec 'pid=$(cat /tmp/worker); test "$pid" -gt 1; kill -9 "$pid"'
ready
end="$(date +%s%N)"
count="$(docker inspect -f '{{.RestartCount}}' "$id")"
test "$count" = 1
printf '{"restart_count":%s,"command_to_ready_ms":%s}\n' "$count" "$(((end-start)/1000000))" >"$dest/restart.json"
pid="$(docker top "$id" -eo pid,args | awk '$2 ~ /python/ && /uvicorn/ {print $1;exit}')"
test -n "$pid"
python3 -m lab.recorder_checks "$dest" --pid "$pid"
