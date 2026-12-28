# Can a recorder signal reduce unnecessary retries?

Two Raspberry Pi 4 boards ran three successive campaigns with the [same fault schedule](paired-protocol.md). Each campaign issued 2,520 synthetic readings across 105 policy trials. Each cell below shows **stored / confirmed / extra arrivals** for 120 issued readings in five blocks. Storage and confirmation have different cutoffs. Extra arrivals are repeated IDs observed at the receiver database. They exclude control traffic and failed writes.

## Durable channel across revisions

| Condition | Original (9d6236b) | Paced (bbcaae4) | Recorder signal (1a6d170) |
|---|---:|---:|---:|
| baseline | 120 / 120 / 2 | 120 / 120 / 0 | 120 / 120 / 0 |
| receiver | 120 / 120 / 120 | 120 / 120 / 19 | 120 / 120 / 1 |
| broker | 103 / 103 / 0 | 90 / 84 / 1 | 120 / 120 / 0 |
| publisher | 120 / 120 / 7 | 120 / 120 / 0 | 120 / 120 / 0 |
| link | 120 / 120 / 212 | 120 / 120 / 66 | 120 / 120 / 2 |
| lock | 120 / 120 / 15 | 120 / 120 / 0 | 120 / 120 / 0 |
| cpu | 120 / 120 / 5 | 120 / 120 / 0 | 120 / 120 / 0 |

Pacing alone cut extra arrivals during the link interruption from 212 to 66 but stored only 90 broker-restart readings, down from 103. After a broker restart, a publisher can reconnect before the recorder has subscribed again. The final revision waits for a non-retained QoS 0 signal on the receipt topic. The recorder sends one every 200 ms while subscribed. The sender forgets readiness after 550 ms or on disconnect. The sender defers repeat submissions for 1.25 seconds and selects at most 16 pending readings per retry pass. Only a matching receipt after commit marks a row confirmed.

## Final revision compared with concurrent controls

| Condition | Clean | Persistent | Durable |
|---|---:|---:|---:|
| baseline | 120 / 120 / 0 | 120 / 120 / 0 | 120 / 120 / 0 |
| receiver | 34 / 34 / 0 | 120 / 120 / 1 | 120 / 120 / 1 |
| broker | 36 / 36 / 0 | 36 / 36 / 0 | 120 / 120 / 0 |
| publisher | 120 / 120 / 0 | 120 / 120 / 0 | 120 / 120 / 0 |
| link | 34 / 34 / 0 | 120 / 120 / 3 | 120 / 120 / 2 |
| lock | 100 / 100 / 0 | 100 / 100 / 0 | 120 / 120 / 0 |
| cpu | 120 / 120 / 0 | 120 / 120 / 0 | 120 / 120 / 0 |

The final durable channel stored and confirmed 840 of 840 readings by observation cutoff. Only 525 of 840 met the 500 ms confirmation target. During broker restart that was 34 of 120, compared with 120 of 120 at baseline. All five broker-restart blocks stored 24 of 24. Across the campaign there were three extra durable arrivals. The recorder log contained 60 SQLite OperationalError events across channels during a campaign that included deliberate write locks. The count alone cannot attribute individual errors to a fault. No separate recovery replay was needed in this final run. All 420 original databases across the two retests passed SQLite integrity checks and matched the exported rows.

## Limits and reproduction

The readiness signal is a hint. It cannot certify database health or authenticate a peer. Both clients must support this version. Lost signals can postpone sends, and periodic signals consume bandwidth. A private broker and dedicated tunnel isolated this test. Production deployments need separate identity and topic permissions. No quantum equipment or real key distribution was involved.

Revisions ran in sequence on one hotspot. Short windows, shared load and reconnection timing limit causal interpretation. Counts describe these runs only. Compare the three channels within each campaign first. The original attempt counter and confirmation timestamp differ from the later instrumentation as explained in the protocol. Avoid comparing latency across revisions. Clock probes bound sampled offsets only. Confirmation timing uses the sender clock. Historical firmware flags were present, but none of the start snapshots showed active low-bit warnings.

Check out the listed revisions for the corresponding runners. Follow the protocol with a fresh study UUID per campaign. Run `python -m pytest -q tests/test_paired_evidence.py` at the current revision to recompute counts from all three traces. The [original results and replay](paired-results.md) remain separate.

- Paired [summary](paired-summary.csv), [trace](paired-trace.csv), [clock probes](paired-clocks.csv)
- Audit [summary](audit-summary.csv), [trace](audit-trace.csv), [clock probes](audit-clocks.csv)
- Latest [summary](latest-summary.csv), [trace](latest-trace.csv), [clock probes](latest-clocks.csv)
