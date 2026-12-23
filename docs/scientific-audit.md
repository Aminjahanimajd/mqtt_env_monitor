# Scientific audit of the two-board experiments

24 December 2026 · Independent recount of the saved observations, not an independent replication.

**Verdict.** The measurements support a working testbed and a repeatable comparison of alarm scheduling under the chosen trace. They are useful for an engineering scholarship and a pilot study. The data do not establish production guarantees, a general benefit from reserving credits, or performance of a physical quantum network.

## What survived verification

| Claim | Finding | Appropriate interpretation |
| --- | --- | --- |
| 15 monitoring trials | 675 planned sends, 48 intentionally skipped, 627 accepted, 627 matched. 720 probes, 48 simulated read errors, 48 service errors and 48 low-reserve responses. | 100% matching conditional on client acceptance. 92.9% of scheduled messages were recorded. No packet-loss rate can be inferred. |
| Persistence | 30 CSV/JSON exports matched recorded download hashes and the two representations agreed on evidence. | Evidence of persistence and export consistency for this experiment. Copies and formats do not add independent trials. |
| Status timing | Case medians around 6.6–6.7 ms. Estimates of reconnect-to-first-fresh-reading had bounds starting at zero. | Local mock HTTP round trips on B and application-level recovery estimates. No fiber, post-5G or one-way latency claim. |
| Original scheduling | 18 trials, 1,440 scheduled readings. Under scarce credits, 45/45 timely alarm ACKs for combined priority and reserve versus 0/45 FIFO. Six pending databases replayed. | Three repeats per condition. A useful preliminary observation. The direct arm omits a backlog and uses different acknowledgement handling. It is not a clean comparison of queue order alone. |
| Replay | 1,235 original unique receipts, 31 queued and 174 skipped. Replay produced the expected 1,266 unique records and one extra copy. | Recovery from saved database copies with replenished simulated supply. Not an exactly-once protocol or proof against power loss. |
| 36-trial follow-up | All 2,880 scheduled samples accounted for. FIFO, priority and combined policies met 0, 150 and 180 deadlines out of 180 alarm readings each. | Priority improved alarm count in all 12 blocks. Adding the reserve improved three blocks, tied in nine and had a median paired change of zero. |
| Routine traffic | Timely routine confirmations were 240, 240 and 234 of 780. FIFO eventually stored the most records. | The combined policy met alarm deadlines while just 30% of its routine traffic met the same deadline. A cost that must be reported. |
| Recovery | Median first new ACK after restore was 5.35, 0.95 and 0.84 seconds. Median time to finish the outage batch was 4.86, 7.57 and 8.35 seconds among completed batches. | These are different endpoints. Priority-only had one incomplete batch. Conditional medians and p95 of acknowledged samples omit unresolved work. |
| Resources | Follow-up sender and receiver peak sampled RSS 26.41 and 26.78 MiB. Peak temperatures 52.09 and 54.04 °C. No flags in measured windows. | Process snapshots at about 1 Hz, not whole-stack peaks. No evidence that thermal throttling explains the result. Short spikes can be missed. Network byte counters are interface-wide. |
| Recorder restart | Two purposefully crashed test workers returned after 4.586 and 4.467 seconds. Both retained the two previously committed probes and marked the interrupted run. | Command-to-readiness includes Docker and polling. No seamless resumption, no real power cut, and too few events for a recovery SLA. |
| Optional resource fields | Four pairs of 12 probes. Median difference +0.0019 percentage points of one core, 0 MiB sampled RSS, +681 JSON bytes per run. CPU differences had both signs. | No reliably resolved CPU or RSS increase. The memory controller was unavailable, external RSS remained measurable. Per-pair deltas and probe sizes can be recounted. Raw 250 ms process snapshots were not retained, so the aggregate CPU/RSS cannot be independently regenerated. |
| Forecast | Recomputed synthetic scores matched. Wear MAE improved 1.161 to 0.466. Temporary-rise MAE worsened 0.884 to 1.408 with 64 false warning windows and 0/16 hits. Step MAE worsened 0.765 to 1.292. Steady MAE worsened 0.295 to 0.333. | A teaching example. Only ten synthetic histories per category. Windows overlap, predictions are rounded for scoring, and the carry-forward comparator cannot issue advance alarms when evaluation selects only currently subthreshold points. No field predictive-maintenance claim. |
| QKD and QNE | Simulated counts and outages, status response fields, local file import and arithmetic tested. | No real keys, optical link, BB84 implementation, certified interoperability, quantum fidelity measurement or independent QNE simulation run. |

## Correcting the cutoff

The receiver query counts every row when the final database is inspected. It did not filter by the sender's stop time. The receiver timestamps are taken before commit on a different board. The verified counts therefore distinguish sender-observed confirmation from eventual receiver storage.

| Policy | ACK logged by sender cutoff | Unique rows eventually on B | Unconfirmed on A |
| --- | ---: | ---: | ---: |
| FIFO | 908 | 908 | 52 |
| Priority only | 823 | 824 | 137 |
| Priority plus reserve | 870 | 871 | 90 |

Priority block 11 sequence 48 appeared 425 ms after the end by nominal wall clocks. Combined block 4 sequence 62 appeared 997 ms after. Successful transactions in those trials suggest offsets of roughly 39–48 and 12–22 ms respectively. These are diagnostics, not calibrated timing bounds. Do not equate receiver storage with confirmation at cutoff. The two-second deadline uses only A's monotonic clock and is unaffected.

## Stress-testing the interpretation

The workload emits 4 readings per second and supplies 4 credits per second outside the six-second outage. The initial reserve is capped at five. Each attempt costs a credit. The workload therefore has little spare capacity to clear a backlog, a condition that strongly disadvantages FIFO. All FIFO alarms were eventually acknowledged, with delays of 5.02–5.83 seconds. The alarm bursts always occur in the same position relative to the faults.

| Deadline, seconds | FIFO | Priority | Priority with reserve |
| ---: | ---: | ---: | ---: |
| 0.5 | 0 | 60 | 80 |
| 1 | 0 | 105 | 133 |
| 1.5 | 0 | 139 | 174 |
| 2 | 0 | 150 | 180 |
| 3 | 0 | 162 | 180 |
| 5 | 0 | 167 | 180 |
| 8 | 180 | 174 | 180 |

The deadline sweep is retrospective. It is not a validation of an industrial deadline. The nearest recorded alarm was 47.5 ms from the 2 s threshold. Scheduled release, not actual send time, defines the delay. The maximum measured scheduling lag across all readings was 49.2 ms.

**Timeout imbalance is the main threat to the reserve claim.** FIFO had no timeouts. Priority had 23, including 12 in block 11. The combined policy had four. All three gains over priority alone occurred in blocks with priority-only timeouts. In blocks 2, 5, 7, 9, 10 and 12, where no policy had timeouts, the counts were 0/90, 90/90 and 90/90. This is a diagnostic subset only. Removing trials according to outcomes can introduce bias. Keep the full dataset. Retries might reflect network conditions, policy behaviour, or both. The policies ran sequentially rather than on identical packet-delay traces.

Do not base uncertainty estimates on 180 independent alarms. There are 12 matched blocks on one pair of boards, one hotspot and one fixed synthetic trace. Repeat across days with varying burst timings, offered load and replenishment. Replay identical delay/loss schedules across arms. Include a reserve-only rule with an explicit queue discipline if estimating a factorial interaction. Log transport and application timestamps, clock uncertainty, independent network controls and raw resource snapshots. Establish the alarm deadline before testing with a domain partner.

## Integrity and interruption log

- Matched all 74 sender files and three receiver files of the follow-up with board-side hashes. Recounted the public-format extracts against journal events and receiver databases. Three private ZIP files passed CRC checks. These are consistency checks. No independent signed chain of custody exists.
- In the older study, the receiver rebooted and its resource CSV ended with 2,202 zero bytes. The working CSV matches the original with precisely those bytes removed. SQLite recovery from the original database and WAL reproduced the receipt identifiers, digests and copy counts. Every measured run had at least 23 receiver resource samples. Sender database copies differ from their archive only in [SQLite file header counters and writer version](https://www.sqlite.org/fileformat.html#the_database_header). No evidence of changed measurement payloads was found.
- First overnight observation, 23–24 December, Messina time. Both observers recorded all 207 scheduled slots before the manual restart. A had four timeouts and 37 URL errors in consecutive slots between 00:06:18 and 00:12:58. B's local API succeeded 207 times and reported 41 stale observations. This pattern is consistent with a disrupted path between boards. The logs do not identify a person, prove a hotspot failure, or exclude every form of interference.
- The replacement run began 24 December at 00:18:59, with a new database on each board. A brief stale reading on B at slot 9 is retained. The observers check the same dashboard, with A reaching it through SSH. A ten-second sample is not a packet count or continuous availability measurement. Do not restart merely because a normal failure is observed. Preserve both datasets.

## Reproduction

From the repository root with the private archives present, use `python -m lab.scientific_audit run-data`. With only the sanitized evidence use `python evidence/verify.py` and `python lab/study_extract.py evidence/ablation`. The latter two check supplied records, not original instruments. No new physical trial is included in this audit.
