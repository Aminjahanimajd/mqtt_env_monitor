# What failed when the dashboard went quiet?

**18 December 2026 · Single-host functional experiment.** During all 48 deliberately failed dashboard reads, the recorder continued sampling. All 48 MQTT messages scheduled inside those windows reached it. The status-service fault produced a different pattern. Dashboard reads worked while the recorder saw HTTP 503 from the simulated service. Disconnecting the publisher alone left both HTTP paths working.

## Measured results

Three 48-second runs per row. Counts are totals across repeats. Each row has 144 status probes and 135 scheduled readings. HTTP figures are the median of three per-run medians with their range, in milliseconds.

| Intervention | Matched / accepted | Skipped | Run API 503 | Buffered probes | Status 503 | Low reserve | HTTP ms [range] |
|---|---:|---:|---:|---:|---:|---:|---:|
| Normal | 135/135 | 0 | 0 | 0 | 0 | 0 | 2.38 [2.16–2.60] |
| Monitoring read interruption | 135/135 | 0 | 48 | 48 | 0 | 0 | 2.30 [2.29–2.68] |
| Status failure | 135/135 | 0 | 0 | 0 | 48 | 0 | 2.54 [2.43–2.76] |
| Low reserve | 135/135 | 0 | 0 | 0 | 0 | 48 | 2.45 [2.21–2.71] |
| MQTT client disconnect | 87/87 | 48 | 0 | 0 | 0 | 0 | 2.31 [2.06–2.37] |

All 627 accepted sends matched unique receipts. Zero duplicates, unmatched sends, foreign messages, late ticks or rejections were observed. The 48 skipped ticks were never submitted to MQTT. All 720 scheduled probes have records, including the 48 intentional status errors. Low reserve returned HTTP 200 and a simulated count of four. A 503 left the count unknown.

From reconnect initiation to the first fresh recorder receipt the estimated bounds were 13.4–23.8 ms, 0–9.1 ms and 21.8–33.1 ms. The zero lower bound reflects measurement uncertainty. See the [clock and marker method](two-pi.md#reading-the-evidence).

## Reproduce on a laptop

Recorded with sender 12872c4, Windows x64 Python 3.13.14, Docker Desktop Linux x86-64 Engine 29.4.0, Compose 5.1.2, Python 3.13.18 in the app image, Mosquitto 2.1.4, MQTT QoS 0 over loopback and Docker bridge. The later kit adds API readiness polling before measurement. Start in a Python virtual environment with Docker available. Use a fresh project name and free ports.

```sh
python -m pip install -r lab/requirements.txt
export MQTT_PORT=28883 DASHBOARD_PORT=28000
stack() { docker compose -p phoqrepeat -f docker-compose.yml -f compose.lab.yml --profile demo "$@"; }
stack build dashboard
stack up -d --no-build
python -m lab.run --version "$(git rev-parse HEAD)" --environment "$(uname -sm) Docker" \
  --transport "loopback + Docker bridge" --output run-data/repeat \
  --cases telemetry normal link service reserve --repeat 3
python -m lab.analyze run-data/repeat --matrix
stack down
```

The same case order was repeated three times. Background build and test activity varied. The short trials and shared machine limit performance comparisons. Neither delivery guarantees nor radio, optical QKD or physical Pi performance follow from these results.

## Two-minute demonstration

1. **0–20 s** Show the [two-board diagram](two-pi.md). Explain why an old temperature on screen can have several causes. Show the run ID linking the sender log to the recorder.
2. **20–50 s** Open a completed link trial. Point to the 16 failed reads, the 16 buffered probes and the numbered temperatures recorded throughout the interruption.
3. **50–80 s** Compare a service failure with low reserve. An unavailable endpoint leaves the count unknown. A reachable endpoint can report four available keys. Both allow telemetry to continue.
4. **80–110 s** Show the disconnect, skipped ticks and reconnect in the sender log. Trace the first fresh sequence in the recorder export. Account for all 45 scheduled readings as 29 delivered and 16 skipped.
5. **110–120 s** State the limit. These measurements establish the fault signatures on a laptop. The next test separates the sender and recorder onto physical boards.
