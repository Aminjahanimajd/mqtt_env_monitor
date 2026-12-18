# Two-board telemetry experiment

When the dashboard stops updating, which layer lost visibility? Use synthetic temperature readings and simulated QKD status only. No real key material, optical link, Sicily ring or post-5G access is involved.

```text
Pi A   Python publisher ── MQTT QoS 0 via SSH ──► Pi B   Mosquitto ─► recorder ─► SQLite
       controller       ── HTTP via SSH ───────►        dashboard ─► recorder ─► QKD mock
Laptop browser          ── HTTP via SSH ───────►        dashboard
```

## Before connecting

Confirm access, power supplies, cables, storage cards, network, Docker permission and return date with the owner. Preserve existing cards and data. On each board record model, RAM, OS, architecture, Python version, free disk space, clock sync and any thermal or power warning. Keep addresses, serial numbers, usernames and credentials out of evidence. Prefer isolated Ethernet. Use Wi-Fi only if approved and record the actual transport.

```sh
uname -m
cat /etc/os-release
free -h
df -h .
timedatectl show -p NTPSynchronized
python3 --version
command -v vcgencmd >/dev/null && vcgencmd get_throttled
```

B needs 64-bit ARM Linux, Python 3, Docker with Compose 2.24.4+ and enough space for both the unpacked tar and loaded images. A needs SSH, Python 3.11–3.13 and venv. Use a fresh directory per kit. Compare the archive SHA-256 with the build output before unpacking. Check SSH host fingerprints with the owner.

## Start B first

Check that the project name phoqpi, volumes, tags and loopback ports 28000 and 28883 are free or belong to this experiment. Keep Compose profiles unset. The broker allows anonymous access. Use only a trusted machine and keep both ports on loopback.

```sh
docker compose version
docker compose ls -a
docker volume ls --filter name=phoqpi
ss -ltn
tar -xzf pi-b.tar.gz
cd pi-b
sh lab/receiver.sh start
sh lab/receiver.sh status
```

Confirm four running services including a healthy broker. The bundled sensor must be absent. Stop if checks fail. On A keep this tunnel open in its own terminal, replacing USER and PI_B locally.

```sh
ssh -NT -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 \
  -L 127.0.0.1:28883:127.0.0.1:28883 -L 127.0.0.1:28000:127.0.0.1:28000 USER@PI_B
```

On the laptop use a separate connection and open http://127.0.0.1:38000 in a browser. Keep this connection available throughout the interruption. Avoid concurrent tests or manual markers.

```sh
ssh -NT -o ExitOnForwardFailure=yes -L 127.0.0.1:38000:127.0.0.1:28000 USER@PI_B
```

## Run on A in another terminal

```sh
tar -xzf pi-a.tar.gz
cd pi-a
sha256sum -c SHA256SUMS
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --find-links=wheels -r lab/requirements.txt
python -m pip check
printf 'Enter both board models, RAM, OS versions and Docker version: '
read -r setup
printf 'Enter actual transport including SSH and Ethernet or Wi-Fi: '
read -r transport
trial() {
    python -m lab.run --version "$(cat VERSION)" --environment "$setup" --transport "$transport" "$@"
}
trial --duration 12 --cases normal --output commissioning
python -m lab.analyze commissioning
```

Verify 9 unique matches, 12 probes and no other stream in the export. Check the same run ID on the laptop, export CSV and JSON and verify the last reading stops advancing when the trial ends. Keep commissioning separate. Use a fresh output directory for each matrix.

```sh
trial --cases telemetry normal link service reserve --repeat 3 --output matrix
python -m lab.analyze matrix --matrix
```

Copy the entire matrix folder, VERSION and B's images.txt to the laptop over the approved connection. Repeat analysis from the repository with Python 3.11+ and the copied directory path. Retain all incomplete runs and deviations separately from repeats. Record power, cooling, competing loads, clock status, order and actual network in a field note. When finished, close the SSH forwards with Ctrl+C and run `sh lab/receiver.sh stop` on B from pi-b. This removes the lab containers and network and keeps volumes and images. Confirm any further cleanup with the owner. Never reset Docker or delete borrowed data.

If B alone works, use the laptop as A with the same forwards. If the stack cannot run on the boards, retain laptop evidence and label its environment.

## Reading the evidence

Each run has a manifest, sender.jsonl, report.json and report.csv. A records scheduled ticks, attempts, outcomes, connection changes, UTC and monotonic time. B polls once per second for 48 seconds. A starts after recorder readiness and schedules seconds 1–45, leaving three seconds for delivery. Events during seconds 16 through 31 are the intervention. A and B have separate monotonic origins. Compare IDs across machines. The script records observed event times and flags window deviations.

| Case | Expected signature during the intervention |
|---|---|
| normal | 16 matched readings, 16 healthy probes |
| link | 16 run API reads return 503 while B records 16 locally buffered probes |
| service | B receives 16 simulated status HTTP 503 responses. Key count is unknown |
| reserve | 16 successful status responses report four stored keys each |
| telemetry | A disconnects its MQTT client, skips 16 ticks and reconnects. SSH, HTTP and B remain available |

The link case simulates the monitoring read path. The telemetry case exercises a real client disconnect with planned suppression of sends. Neither simulates a cable cut. The runner stops on setup or export errors. Preserve the folder, inspect B, wait for the trial to finish or confirm cancellation before retrying.

- Match unique (stream, sequence) within run ID against client acceptances. A zero denominator gives no percentage. Report missing, duplicate, foreign, rejected, late and skipped events separately. Middle matches require both a scheduled middle tick and arrival inside B's middle interval.
- Recovery starts immediately before reconnect. B timestamps a marker before that operation and the first fresh matched receipt. Subtract up to the entire marker round trip on A from the difference for the lower bound. Allow 1 ms for rounding and assume negligible clock-rate drift over this interval. This measures application recovery, including reconnect and publishing. It cannot establish one-way latency.
- HTTP duration measures B's simulated status request and handling. CPU uses the difference in recorder cgroup microseconds divided by elapsed microseconds, times 100. Peak memory is the highest sampled recorder cgroup usage in MiB. Missing counters stay unavailable. Report medians and ranges per scenario. Review runs.csv and summary.md together. Three short trials support a functional demonstration only.

## Rebuild the offline kits on the laptop

Use a clean checkout, Python 3.11+, Docker with ARM64 build support and a recent CLI supporting platform-specific image save. Keep the printed hashes. Rebuilding with newer base images can change the artifacts. Preserve the original tarballs and image IDs to repeat an exact deployment.

```sh
python -m pip download --only-binary=:all: --python-version 3.11 -r lab/requirements.txt -d run-data/wheels
docker buildx build --platform linux/arm64 --load -t phoqpi-demo:latest -f dashboard/Dockerfile .
docker pull --platform linux/arm64 eclipse-mosquitto@sha256:fa12172a051310efe5bcb7a6a11b77bd5faacb82cbacd7742aa758bf024fd8e4
docker tag eclipse-mosquitto@sha256:fa12172a051310efe5bcb7a6a11b77bd5faacb82cbacd7742aa758bf024fd8e4 phoqpi-broker:2.1.4
python -m lab.package
```

Only copy the appropriate archive from run-data/kits to each board.
