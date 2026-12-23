# Alarm scheduling on two Raspberry Pi 4 boards

23 December 2026 · 36 trials · 2,880 scheduled readings · 12 matched blocks

**Changing the queue order made the largest consistent difference.** Moving alarms ahead of routine samples increased timely alarm confirmations in all 12 blocks. Adding a two-credit reserve on top of that improved three blocks and tied in nine. Under the tested interruption, the combined policy met every alarm deadline, while FIFO stored the most total readings.

| Policy | Timely alarm ACKs | Timely routine ACKs | Confirmed by cutoff | Eventually stored | Pending on sender | Extra copies | Timeouts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| FIFO | 0/180 | 240/780 | 908/960 | 908/960 | 52 | 0 | 0 |
| Priority only | 150/180 | 240/780 | 823/960 | 824/960 | 137 | 22 | 23 |
| Priority with reserve | 180/180 | 234/780 | 870/960 | 871/960 | 90 | 4 | 4 |

An alarm is timely if the sender sees the receiver's application acknowledgement within two seconds of scheduled generation. All 180 FIFO alarms eventually reached storage by cutoff. Each priority arm had one record present in the final receiver database without a sender acknowledgement at cutoff. Both appear to have reached the receiver late. Storage comparisons below use eventual counts. See the [scientific audit](scientific-audit.md). A duplicate means another delivery of the same (run, sequence) item, not an extra unique row.

## Within-block comparisons

| Change | Timely alarms per trial, median [range] | Stored readings per trial, median [range] |
| --- | ---: | ---: |
| Priority minus FIFO | +15 [+4, +15] | −1 [−46, +2] |
| Reserve plus priority minus priority | 0 [0, +11] | −1.5 [−9, +43] |

The aggregate storage gain from adding a reserve was concentrated in a few runs. It stored fewer readings in eight of the twelve paired comparisons. Priority-only block 11 had 12 timeouts, 12 extra copies and only 30 stored rows. This run is retained. The logs show retries and delayed acknowledgements but do not establish the underlying network cause. The reserve comparison is descriptive and specific to this workload. Treat each block as a repeated comparison, not each alarm as an independent experiment.

## Recovery and resource use

| Policy | Median first new ACK after restore | Outage batch fully acknowledged | Median batch time among recovered trials | Median sender / receiver CPU |
| --- | ---: | ---: | ---: | ---: |
| FIFO | 5.352 s | 12/12 | 4.860 s | 3.51% / 0.99% |
| Priority | 0.949 s | 11/12 | 7.571 s | 3.85% / 0.93% |
| Priority with reserve | 0.840 s | 12/12 | 8.346 s | 3.89% / 0.94% |

The first new ACK concerns a reading scheduled after the link returned. The outage batch contains every reading scheduled during the six-second disconnection. Faster confirmation of new events came with slower recovery of this batch. The batch statistic for priority excludes the one trial that did not drain before cutoff.

Peak sampled RSS was 26.41 MiB on the sender and 26.78 MiB on the receiver. Board temperatures peaked at 52.09 °C and 54.04 °C respectively. No flagged firmware samples were observed. CPU uses one core as 100% and covers each experiment process including its own sampler.

## Recount

Run `python lab/study_extract.py evidence/ablation` to verify [sample-level counts](../evidence/ablation/samples.csv) against the [trial table](../evidence/ablation/trials.csv). The [paired differences](../evidence/ablation/paired.csv) show every block. Raw board logs remain private.

## Scope

Both boards were Raspberry Pi 4B models with 4 GB RAM, running Linux on ARM64. MQTT QoS 1 ran through the lab SSH tunnel over the shared phone hotspot. Both boards reported synchronized clocks before measurement. Latency uses the sender's monotonic clock. For the precise workload, recording procedure and verification commands, see the [study guide](two-pi-study.md). The repeated ordering was balanced. Results are specific to one device pair, one deterministic pump trace, simulated key credits and a two-second experimental deadline. These measurements do not establish optical performance, security, or production reliability.

## Separate recorder checks

In two isolated failure injections on Pi B, Docker restarted the disposable recorder once per injection. Time from command initiation to a successful readiness request was 4.586 and 4.467 seconds. Both reopened the existing database with the original job marked interrupted. The committed prefix survived and resending the same job ID did not start an unintended second job. A fresh capture succeeded. These times include command and observation delays.

The first cost series was stopped because the board did not expose cgroup memory.current. The revised check retains the missing value, verifies CPU counters and measures worker RSS independently through /proc. No boot settings changed. The [complete repeat](../evidence/ablation/recorder-cost.csv) contains four pairs, 96 HTTP probes and no sensor traffic on the recorder topic. Median paired changes with resource capture enabled were +0.0019 percentage points of one core, 0 MiB of sampled peak RSS and +681 bytes of compact JSON per 12-probe run. CPU differences ranged from −0.2438 to +0.2441 percentage points. These short measurements cannot resolve a reliable CPU or memory increase. They measure the optional resource fields only.
