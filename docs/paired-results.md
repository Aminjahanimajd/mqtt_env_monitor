# What survived an interruption?

Two 4 GB Raspberry Pi 4 boards ran 35 matched scenarios on a 2.4 GHz phone hotspot. Each scenario exercised three channels concurrently. Across five blocks, each channel issued 120 synthetic measurements per condition. A total of 2,520 issued records were reconciled against an independent receiver database. The workbench's simulated QKD supply was outside this experiment.

**The durable policy preserved more measurements during broker restarts but did not make them timely.** It recorded 103/120 unique measurements by the receiver cutoff versus 36/120 for each alternative. Only 34/120 had application confirmation within 500 ms, compared with 35 for clean and 34 for persistent.

| Condition | Clean stored | Persistent stored | Durable stored | Durable extra arrivals |
|---|---:|---:|---:|---:|
| Baseline | 120 | 120 | 120 | 2 |
| Recorder restart | 34 | 120 | 120 | 120 |
| Broker restart | 36 | 36 | 103 | 0 |
| Publisher restart | 120 | 120 | 120 | 7 |
| Test link disconnected | 32 | 120 | 120 | 212 |
| Receiver database locked | 100 | 101 | 120 | 15 |
| CPU contention | 120 | 120 | 120 | 5 |

The broker held sessions in memory. Restarting it removed session state. The subscriber session alone was effective when the recorder restarted while the broker stayed up. Under link interruption the persistent policy stored all 120 with two extra arrivals, compared with 212 extra arrivals under the durable policy. Application retries can amplify traffic. Extra arrivals are counted at the database and cannot quantify wire bytes. No policy won every metric.

### Recovery after cutoff

The five durable broker-restart trials stored 20, 15, 22, 23 and 23 of 24 records. These were the only durable trials with unconfirmed IDs. After stopping the writers, each pair of ledgers was backed up using SQLite. The operator ran a fresh isolated broker and replayed the pending queue on each copy with no new measurements. All 17 pending records were recovered and confirmed. The original totals remain unchanged. This demonstrates operator-assisted recovery under restored connectivity without proving an automatic recovery bound.

### Quality checks and limitations

- Hardware ran Debian 13 ARM64, Python 3.13.5, Paho 2.2.0 and Mosquitto 2.0.21. Firmware snapshots showed historical flags with no active low-bit warning. Trial start temperatures were 50.1–53.1 °C on A and 51.1–53.1 °C on B.
- Preliminary runs exposed a harness import error and a slow storage timeout. Two complete wall-clock campaigns were excluded because relative clock offsets changed by about a second. Their private results were retained separately. The primary campaign used monotonic clocks for scheduling and measurements.
- The receiver applied an offset of −22.413369 s relative to the sender's monotonic origin. This is a difference between boot-relative clocks. Eight SSH timestamp probes per board bounded it at startup and after each block. The largest observed interval endpoint was within 120 ms of the applied offset. This is a sampled bound, not an assurance of continuous synchronization. Do not use these data to infer one-way latency or claim precise alignment of individual fault edges.
- Confirmation delay uses only sender timestamps. The 500 ms indicator is descriptive. All stored and confirmed counts matched at the respective cutoffs in this run. Equal counts are not guaranteed. The lock scenario logged SQLite errors and the protocol tolerates unconfirmed writes.
- Hardware, traffic patterns and block count are limited. Shared-resource interference, SD card latency and reconnection timing could affect results. A simulated test connection drop is distinct from losing the access point. No tail latency or field reliability claim follows from these trials.

### Evidence

[Protocol](paired-protocol.md) · [105 trial rows](paired-summary.csv) · [2,520 sample rows](paired-trace.csv) · [Clock probes](paired-clocks.csv) · [Replay ledger counts](paired-replay.json)

Run `python -m pytest -q tests/test_paired_evidence.py` from the repository root to verify counts from the trace. Match files on trial UUID and policy. Empty confirmation times mean an application receipt was unavailable by the end of observation. Relative timestamps exclude board addresses and raw wall-clock values.
