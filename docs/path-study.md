# What changes when the failed component has a backup?

[All counts and per-block ranges](path-counts.md) · [Original protocol](paired-protocol.md)

## Two-board campaign

A Pi 4 hosted the synthetic publisher and two local Mosquitto instances. A second Pi 4 ran the recorders. Two independent SSH reverse forwards shared one 2.4 GHz hotspot. Five blocks of seven scenarios ran three concurrent policies. Each issued 24 samples per scenario. The primary broker restart and proxy interruption did not take down the second broker or tunnel. Both paths share the same sender board, wireless network and receiver board.

The dual channel confirmed **686/840 within 500 ms**, compared with **520/840** for the concurrent single-path durable channel. During primary broker restart the counts were 120 vs 35 of 120. During the proxy interruption they were 117 vs 34. Both stored 840. The single-path sender ended observation with two receipts missing. Dual generated 158 extra arrivals vs two for durable. During the receiver database lock dual met only 57 deadlines vs 64 for durable and produced 99 extra arrivals. The second broker cannot write through a shared database lock.

Dual uses two clients and one receiving database. The sender prefers the first available path. Recorder readiness signals every 75 ms expire after 210 ms. A retry can become eligible after 225 ms. Durable retains 200 ms signals, a 550 ms expiry and a 1.25 s retry delay. The comparison includes these policy changes. It cannot isolate the effect of broker count alone. More signals and retries cost traffic. These signals do not authenticate a peer.

[Trial rows](dual-summary.csv) · [Sample trace](dual-trace.csv) · [Clock probes](dual-clocks.csv)

## Single-board follow-up

The primary Pi became unreachable after the first campaign was archived. This follow-up uses **one Pi 4**, with both brokers, all clients and the proxy on loopback. Sender and receiver use the same monotonic time base. It evaluates process isolation under contention. It cannot establish cross-device latency or survival of host loss.

Split uses two independent receiver processes and separate SQLite ledgers, with one connection per receiver, clean receiver sessions, suppressed readiness during writes and standby-first retries. Only the primary recorder is stopped or write-locked. The standby stays online. One committed receipt is enough for confirmation. A reading can exist on just one recorder. This provides a second place to record a measurement, without synchronous replication. The analysis joins sequence and issuance timestamp, rejects conflicts, and counts all repeat arrivals. The original databases are kept separate.

In this single-board run all three channels stored and confirmed 840 readings each. Split met 839 deadlines, dual met 697, and durable met 531. Under primary database lock, split met 120/120 deadlines with five extra arrivals and dual met 63/120 with 64 extra arrivals. Across all scenarios split had ten extra arrivals. One split reading missed the deadline during primary proxy interruption. Of the 840 unique split readings, 320 were present only on the standby. Losing that database before consolidation would lose those records. The offline consolidation tool reproduced the per-recorder counts for all 35 trials.

[Trial rows](split-summary.csv) · [Sample trace](split-trace.csv) · [Copies per recorder](split-copies.csv)

## Distributed recorder follow-up

The two Pi 4 boards rejoined the same 2.4 GHz hotspot. One board hosted the publisher and both brokers. The other ran two independent recorder processes and two SQLite ledgers for the split channel. Each broker path used a separate SSH tunnel. The recorder restart and database lock affected only the primary recorder of the split channel. Both recorders share the same board, SD card and network. These results concern process and path failures. A receiver board outage would still remove both recorders.

Of 840 readings on each channel, **834 split, 692 dual and 521 durable** were confirmed within 500 ms. Split recorded 840 unique identities and confirmed 840 by cutoff. It produced 26 extra arrivals. During the primary recorder restart split met 114/120 deadlines. During the primary database lock it met 120/120. See [all controls, conditions and block ranges](path-counts.md).

The primary alone held 489 readings, the standby alone held 332, and both held 19. These counts distinguish a successful single commit from a second durable copy. All 245 SQLite files passed the integrity and exported-row checks. Consolidating the 35 pairs independently reproduced the published per-recorder counts. The largest distance from the applied clock offset to a sampled interval endpoint was 78.6 ms. The 500 ms figure uses the sender clock alone. Sampled offsets characterize scheduling uncertainty and cannot establish one-way delay.

[Trial rows](distributed-summary.csv) · [Sample trace](distributed-trace.csv) · [Copies per recorder](distributed-copies.csv) · [Clock probes](distributed-clocks.csv)

## Reproduction

Use the original protocol with a new study UUID and five blocks per campaign. Run commands in dedicated lab directories with the specified Python environment and local broker binary. Set the same mode for both runners and the analysis commands.

- For the two-board study export PAIRED_DUAL=1. Add a second reverse forward on 127.0.0.1 port 19885 to the same loopback port on the publisher. Use separate SSH processes. The controls are persistent and durable.
- For the single-board study set PAIRED_SPLIT=1 and PAIRED_LOOPBACK=1. Use distinct sender and receiver working directories on the same board. Each needs delivery.py and paired.py. The sender needs the broker binary. Reserve loopback ports 29883 through 29885. Use the same future monotonic start and offset zero. The controls are durable and dual.
- For the distributed recorder campaign set PAIRED_SPLIT=1 and leave PAIRED_LOOPBACK unset. Use the same two forwards as the two-board study. Use the sender start and the measured receiver offset from the original protocol.
- For ledger verification place each STUDY.out log beside the respective STUDY directory in separate sender and receiver folders. Keep SQLite sidecars alongside the stopped ledgers. Run `python -m lab.verify_ledgers TX RX` with the corresponding campaign environment. Verification checks trial UUIDs, database integrity, role and policy, per-board boot continuity, the expected file set and every exported row.
- From the repository root run `python -m lab.delivery_report TX RX summary.csv` and `python -m lab.delivery_trace TX RX trace.csv` on the two runner outputs. For split add `--copies copies.csv` to the trace command. Output paths must be new.
- For each stopped split trial run `python -m lab.consolidate RUNsplit.db RUNspare.db combined.db` on complete SQLite files including any sidecars. Use the trial UUID for RUN. The output is a separate analysis database. Arrival clocks are comparable only on the same boot of the same receiving board.
- Run `python -m lab.compare_paths` to regenerate the counts table and `python -m pytest -q tests/test_paired_evidence.py` to check trace totals. The local broker integration test in tests/test_split.py requires Mosquitto on PATH.

Each scenario uses synthetic readings. The database-lock tests deliberately provoke SQLite timeouts. Neither campaign evaluates quantum hardware, a real access-point loss, an entire host outage or production service availability.
