# Two Raspberry Pi 4 boards · 23 December 2026

The recorder kept receiving MQTT data through all 48 deliberately failed monitoring reads. During simulated QKD outages the monitoring reads succeeded and the status endpoint returned 503. During publisher disconnects the recorder kept sampling QKD status while the sender skipped 48 scheduled readings. Matching the two logs distinguished these three causes of missing information.

## Physical measurements

Each row totals three 48-second trials. All rows have 144 recorded status probes. The HTTP column shows the median of three per-run median status-request durations, with their range in milliseconds. These requests ran inside Pi B.

| Case | Matched / accepted | Skipped | Run API 503 | Buffered probes | Status 503 | Low reserve | HTTP ms [range] |
|---|---:|---:|---:|---:|---:|---:|---:|
| Publisher disconnect | 87/87 | 48 | 0 | 0 | 0 | 0 | 6.690 [6.660–6.695] |
| Normal | 135/135 | 0 | 0 | 0 | 0 | 0 | 6.670 [6.660–7.475] |
| Monitoring interruption | 135/135 | 0 | 48 | 48 | 0 | 0 | 6.635 [6.635–6.690] |
| Status failure | 135/135 | 0 | 0 | 0 | 48 | 0 | 6.695 [6.690–6.700] |
| Low reserve | 135/135 | 0 | 0 | 0 | 0 | 48 | 6.645 [6.630–6.650] |

Across 675 scheduled ticks, 627 sent readings matched unique receipts. Zero duplicates, unmatched sends, unexpected messages, late ticks or rejected sends were observed. In every low-reserve probe the service returned HTTP 200 and a simulated count of four. During status errors the count was unknown. All 30 exports independently downloaded from B through the laptop were byte-identical to A's archived copies.

The three reconnect-to-first-fresh-receipt estimates were bounded by 0–33.9, 0–41.2 and 0–20.6 ms. The marker timing uncertainty admits a lower bound of zero. These observations cannot establish one-way latency or a guaranteed recovery deadline.

## Reproducibility and limits

After the experiment the corrected launcher recreated the four containers while keeping the data volumes. All 30 matrix exports and both commissioning exports still matched the originals byte for byte.

- Two Raspberry Pi 4B rev 1.5 boards, 4 GB each, 64-bit Debian 13, Python 3.13.5. Pi A published synthetic temperatures with MQTT QoS 0. Pi B hosted Mosquitto, the mock QKD service, the recorder with SQLite and the dashboard on Docker 26.1.5 and Compose 2.26.1. MQTT and run-control HTTP used SSH over a 2.4 GHz phone hotspot.
- Both clocks reported synchronized. CPU temperature snapshots before commissioning and after the matrix were 48.7 and 52.1 °C on A, 51.1 and 54.5 °C on B. Both flags were 0x0 at both checks. Per-run recorder CPU estimates ranged from 1.802 to 2.261% of one core. B exposed no memory cgroup controller. Peak container memory is unavailable.
- Software version 911e6c7. The original launch helper rejected the classic Docker config IDs. Both ARM64 IDs were independently matched to the archived config digests before starting Compose. The later fix 31d7bd3 changes only launch verification.
- Follow the [two-board protocol](two-pi.md). A separate 12-second commissioning run matched 9/9 sends and recorded 12 probes. The main trials used the table order three times. From the repository run `python -m lab.analyze PATH --matrix` on the copied matrix directory. While connected to B through the laptop SSH forward, run `python -m lab.verify_exports PATH`.
- Three short repeats on a single hotspot support a functional demonstration. QKD status and monitoring faults were simulated. Only the publisher MQTT client disconnected during the telemetry fault. SSH and Wi-Fi stayed connected. Optical QKD, post-5G behavior, network packet loss and long-term reliability remain unmeasured.
