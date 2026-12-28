# Two-board MQTT fault protocol

## Question

When a receiver or a link fails, which records survive by the deadline for observation? Compare three policies with an identical synthetic trace on each channel. This is a separate study from the QKD key-credit scheduler. It uses no key material or quantum hardware.

| Channel | MQTT 3.1.1 receiver | Application retry |
|---|---|---|
| clean | clean session | no |
| persistent | persistent subscription, stable ID within a trial | no |
| durable | same persistent subscription | SQLite outbox, post-commit acknowledgement and periodic replay |

All channels use QoS 1, record issued IDs, deduplicate on sequence within an isolated run, and send an application receipt after successful SQLite commit. Only durable schedules replay of pending IDs. Sender MQTT sessions are clean. The database uses WAL and FULL synchronization on Linux. An application receipt is independent of MQTT PUBACK. A database write failure is logged and the callback returns, allowing broker-level acknowledgement even though no application receipt was issued.

## Reproduction

Use two dedicated Linux environments with Python 3.13, paho-mqtt 2.2.0 and SQLite. Copy lab/paired.py and lab/delivery.py to a new working directory on each. On A make the Mosquitto 2.0.21 executable available as ./pkg/usr/sbin/mosquitto with its shared libraries on the loader path. It runs in local-only mode. Reserve loopback TCP 19883 on both nodes and 19884 on B. Use an authenticated, host-key-verified SSH reverse tunnel from A to B forwarding B's 127.0.0.1:19883 to A's 127.0.0.1:19883. The recorder on B connects through the local proxy on 19884. The synthetic publisher on A uses the local broker. Never point this runner at an existing service.

Choose one new UUID and a start at least nine seconds ahead in A's Python time.monotonic() domain. Estimate B monotonic time minus A monotonic time in seconds using lab/clock_probe.py with the SSH aliases for A then B. Use existing authenticated SSH sessions or SSH multiplexing for narrow intervals. Recheck the offset after each block. Monotonic origins are host-specific and invalid across reboots. Do not mix wall and monotonic clock domains within a trial. The publisher records issuance and application confirmation on its own monotonic clock. No cross-host one-way latency is inferred. Use these commands on the corresponding boards, launched before the same start. Both runners refuse to overwrite a trial directory.

```sh
python3 paired.py sender "$START" "$UUID" 5 0 > sender.jsonl
python3 paired.py receiver "$START" "$UUID" 5 "$OFFSET" > receiver.jsonl
```

Copy both output streams and retain the per-role logs. In the repository root, run `python -m lab.delivery_report sender.jsonl receiver.jsonl summary.csv`. Output must be a new file. Verify exactly 105 rows per side and review any early exits before analysis. The helper validates trial alignment, ID uniqueness and the inclusion of every acknowledged ID in the receiver database. Each runner also performs a SQLite integrity check.

## Design

Five blocks with seven fault scenarios in random order (Python seed 2812), each nine seconds apart. Each scenario runs all three policies concurrently with randomized launch order. This pairs wireless conditions while allowing contention among policies. It does not estimate isolated peak performance. Target workload is 24 unique samples per policy, spaced 75 ms apart. Sampling IDs are trial-specific. Faults start about 550 ms after the scheduled start, except the publisher test. Duration target is 1.1 seconds. Process startup, network reconnection and retry timing can extend actual disruption.

- Baseline leaves all services running.
- Receiver terminates and restarts the isolated recorder processes with the same IDs.
- Broker restarts the isolated in-memory broker. Broker disk persistence is disabled.
- Publisher stops after a ten-item batch during its acknowledgement window at 1.15 seconds, then issues fourteen more items after restarting with the original ledger. It does not force unacknowledged items to exist at the moment of restart.
- Link interrupts only the B-side test proxy. This models a dropped transport connection with the wireless interface still online.
- Lock holds an exclusive SQLite writer lock on each receiving ledger. Write timeout is 250 ms.
- CPU runs six short CPU workers on B. Their overlap is approximate. No production service is restarted.

For the paired runner, set PAIRED_MONOTONIC=1 on both hosts during any subsequent recovery_copy.py invocation in the same boot. Recover without comparing confirmation times across boots.

Sender acknowledgement collection runs through a 2.3-second grace period after its issuance loop. Receiver cutoff is about 7.1 seconds after the trial origin. Differences in cutoff are deliberate. The recorder may store a measurement after its sender has stopped waiting.

## Interpretation

- Stored counts unique identities from the receiver database. Extra arrivals count successful repeat writes to the deduplication path. They do not measure broker retransmissions or all lost packets.
- Pending is issued minus application-confirmed at the sender cutoff. In the original paired files, attempts count scheduling decisions including offline decisions. In the audit and latest files they count successful local publish submissions recorded in SQLite. A crash can intervene between submission and recording. Neither is equivalent to permanent data loss.
- Confirmation time runs on A from issuance to local recording of the application receipt. The original paired run includes callback queue draining. Audit and latest timestamp the sender callback, before the drain. These are end-to-end application measurements, not network transit times. Use within_500ms over all issued records. Median latency conditions on confirmation and can be biased toward successes.
- next_ack_ms starts at the end of the scripted fault action, which can include relaunch overhead. An empty field means no subsequent acknowledgement was observed or no fault was scheduled. An acknowledgement may belong to a backlog item. This is a recovery indicator, not proof of complete restoration.
- Board temperature and firmware flags are start snapshots. High historical bits can reflect events before the test. Stop on active low-bit warnings. Chronological plots should use each run's own clocks unless uncertainty is bounded.
- Treat a block as a repetition. Measurements within one replay share infrastructure. Avoid independent-sample significance claims or extrapolation to public networks.
