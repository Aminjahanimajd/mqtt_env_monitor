# Two-board study guide

## Question

When a publisher reconnects with a backlog, how much does changing the queue order help? Once alarms have priority, what changes if routine readings must also leave two simulated credits available?

| Arm | Queue order | Credits reserved |
| --- | --- | --- |
| fifo | Oldest first | 0 |
| priority | Alarms first, then sequence number | 0 |
| adaptive | Alarms first, then sequence number | 2 until second 20 |

The first paired comparison is priority minus FIFO. The second is adaptive minus priority. This three-arm design cannot estimate an independent priority-by-reservation interaction.

## Physical setup

Follow [two-pi.md](two-pi.md). A runs the publisher and B hosts Mosquitto and a separate SQLite receiver. Both connect to 127.0.0.1:28883, A through its SSH tunnel. Use a private lab network. Check clocks with `timedatectl`, available storage and firmware flags with `vcgencmd get_throttled`. Use a Python environment with the pinned paho-mqtt dependency. Run from a checkout on each board. A minimal kit needs lab/__init__.py, lab/resilience.py and lab/ablation.py.

Run a separate preflight on fresh paths first. Use the same commands with --smoke appended to both roles, then SIGTERM the receiver and check the archive with `python -m lab.study_report PATH --smoke`. Keep preflight and production output separate.

```sh
# B, from its project folder
python -m lab.ablation receiver receiver
# A, after B reports ready, from its project folder
systemctl --user stop phoqus-live
trap 'systemctl --user start phoqus-live' EXIT
python -m lab.ablation sender sender
systemctl --user start phoqus-live
```

Terminate the receiver with SIGTERM after all 36 trial logs end. Copy both closed directories under the same archive directory. Keep the original databases and journals. Do not copy a live SQLite database without its WAL. The verifier rejects uncheckpointed archives.

```sh
python -m lab.study_report ARCHIVE
python -m lab.study_extract EXTRACT --from-archive ARCHIVE
python lab/study_extract.py EXTRACT
```

The report and CSVs remain in ARCHIVE. The last command requires only Python's standard library. The smaller extract omits host identifiers, run UUIDs and absolute timestamps. It supports recounting receipts and deadlines, while the full archive supports the queue and resource checks.

### Measurements

- Twelve blocks, each with all three policies. Each of six permutations occurs twice. Record the seed, actual execution order and source digests in design.json. Each measurement lasts 24 seconds with a two-second pause before the trial.
- 80 synthetic pump readings at 4 Hz, including 15 alarm readings in two bursts. A deliberately disconnects from 5 to 11 seconds. The five-credit budget replenishes at 4/s except during this interruption. Simulated status is unknown during seconds 14–15. Each send attempt costs one credit. The link carries no real QKD keys.
- B commits before acknowledging. A measures from scheduled generation through application ACK on its own monotonic clock. The two-second deadline is an experimental choice. Unconfirmed samples count against timeliness. Pending rows can overlap stored rows when the ACK is delayed or lost.
- Recovery_ms measures time to the first ACK for a sample scheduled after restoration. Outage_batch_ack_ms measures time until all readings scheduled during the interruption are confirmed. Empty means the batch did not fully recover by cutoff.
- Compare within blocks. Do not treat 180 correlated alarm samples per policy as independent replicates. The 1 Hz resource series measures per-process CPU as a percentage of one core and observed RSS, plus board temperature and throttling flags. Cross-board resource windows use synchronized wall clocks.

## Isolated recorder failure and incremental monitoring cost

On Pi B, with the original phoqpi deployment running, keep sensor/temperature idle. The live CPU feed has a different topic. The following needs authorized Docker access and an unused loopback port 38082. The script creates its own container and disposable database, restarts the isolated worker after a forced failure, and removes only that container on exit.

```sh
sh lab/isolated-recorder.sh NEW_DIRECTORY phoqpi_default
```

A new request runs until at least two probes are committed. After worker failure Docker restarts the container. Verify that the recorder marks the run interrupted, retains committed observations and does not rerun the same ID. Command-to-ready time includes Docker command and polling overhead. A fresh request must work. This is recovery of committed evidence, not seamless continuation.

Four matched pairs alternate resource capture off/on then on/off. Each run has 12 one-second HTTP probes and zero synthetic MQTT messages. A separate observer reads /proc for the worker every 250 ms. CPU uses one core as 100%. RSS is the sampled process footprint. Bytes are compact probe JSON, not filesystem allocation. Signed differences are on minus off. This is the marginal cost of recording cgroup fields. It excludes other processes and cannot establish total monitoring overhead. Small differences can reflect scheduling, process reuse and measurement resolution.

## Simulation interfaces

The [ETSI GS QKD 014 v1.1.1](https://www.etsi.org/deliver/etsi_gs/QKD/001_099/014/01.01.01_60/gs_qkd014v010101p.pdf) status-only mock serves GET /api/v1/keys/demo-peer/status. It uses fictional KME and SAE IDs and includes all eleven required status fields. Other peers return 404. The empty scenario returns zero with HTTP 200. Outage returns 503. The monitor marks previously known counts stale. There is no key delivery, optical channel, mutual TLS or production conformance claim.

Open Demo controls → Quantum Network Explorer to load [QNE-ADK results/processed.json](https://www.quantum-network.com/knowledge-base/experiment-run/). The browser reads up to 4 MiB locally. It counts role outputs and rounds, and averages only explicitly supplied app_receiver.fidelity values. It neither displays raw role data nor derives credit supply from simulator output. A fidelity statistic is not a QKD key rate. The offline importer does not run QNE or require an account.

## Optional deployment and 24-hour observations

Copy the dashboard source files mounted by lab/compose.live.yml and lab/compose.study.yml to the Pi B kit, preserving relative paths. Copy verified study.html into dashboard/static. Create the empty directory dashboard/static/observations for aggregate JSON only. Pass MQTT_PORT=28883 and DASHBOARD_PORT=28000 to Compose explicitly, including after any privilege boundary. Append -f lab/compose.study.yml after the existing live and results overlays. This sets restart unless-stopped on the four services. Apply while idle, preserving volumes, without building or pulling images. Check /health and /api/overview before starting.

Run lab.soak separately on both boards from the project directory. It needs standard Python on Linux and the live CPU overlay. B queries its local dashboard. A uses its existing SSH tunnel to query the same dashboard. Each board independently observes its own temperature and firmware state. Only B publishes its aggregate summary.

```sh
# A
python3 -m lab.soak observation
# B (adjust the public path to the deployed dashboard)
python3 -m lab.soak observation --publish dashboard/static/observations/receiver.json
```

Use a supervised service for unattended runs. Leave power and the local network available. The program stops after 8,640 scheduled ten-second slots. Reusing the same directory after a restart preserves the original window and never fills skipped slots with fabricated readings. Do not run two observers against one database. Reports update once a minute and at completion. Samples are periodic observations, not proof of uninterrupted operation. A missing checkpoint, an API failure, a paused feed and stale telemetry are distinct. Store raw databases privately. The laptop is not required for collection.
