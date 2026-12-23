# Evidence for the Raspberry Pi experiments

Run `python evidence/verify.py` from the repository root to reproduce the delivery totals and timing summaries from the exported records. No broker, hardware or Python packages are needed.

| File | Unit | Purpose |
|---|---|---|
| [monitoring.csv](monitoring.csv) | 15 trials | Fault type, scheduled ticks, accepted messages, receipts and status probes |
| [scheduling.csv](scheduling.csv) | 18 trials | Delivery, readiness, scheduling costs and resource measurements |
| [samples.csv](samples.csv) | 1,440 individual samples | Policy, profile, repeat, sample number, alarm flag, receipt, pending or skipped status and first acknowledgment time |

Join the two scheduling tables on profile, policy and repeat. Sample n was due at n/4 seconds on the sender clock. Subtract that from ack_s for confirmation delay. Blank ack_s means no acknowledgment recorded by the cutoff. Receiver writes and sender acknowledgments were checked separately. Alarm bursts contain correlated readings.

The [monitoring suite](../docs/physical-results.md) used MQTT QoS 0. Its 627 matched receipts are relative to accepted sends. The [scheduling suite](../docs/resilience.md) used QoS 1 and a separate application acknowledgment after storage. Its denominator includes every planned sample. Keep the two suites separate.

These are de-identified extracts. The verifier checks design coverage and internal consistency. Independent raw-log collection, measurements of optical security and external reproduction are outside that check. The scheduling collector used for these tests is preserved at commit 7b79ee5.
