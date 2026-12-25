# Two Raspberry Pi 4 boards, six alarm scheduling rules

25 December 2026 · AI-PHOQUS preparation · Independent engineering demonstration

**At the two-second target, four rules tied.** Priority, reserve only, priority with reserve and weighted round robin each confirmed all 180 alarms on time. Among those four, weighted round robin confirmed the most ordinary readings by the end of the run. At the exploratory half-second target, priority with reserve confirmed 102 alarms versus 48 for weighted round robin. The choice depends on the deadline and how much routine traffic can wait.

[Explore deadlines](../evidence/factorial/factorial.html) · [72 trial rows](../evidence/factorial/trials.csv) · [Policy totals](../evidence/factorial/summary.csv) · [Paired changes](../evidence/factorial/paired.csv) · [Effects](../evidence/factorial/effects.csv)

| Rule | Alarm ACK by 0.5 s | Alarm ACK by 2 s | Ordinary ACK by 2 s | Ordinary ACK by cutoff | Unique stored | Pending |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| FIFO | 0 | 0 | 239 | 731 | 911 | 49 |
| Priority | 91 | 180 | 240 | 714 | 896 | 66 |
| Reserve only | 48 | 180 | 239 | 717 | 899 | 63 |
| Priority + reserve | 102 | 180 | 240 | 708 | 888 | 72 |
| Earliest deadline | 0 | 0 | 240 | 732 | 912 | 48 |
| Weighted round robin | 48 | 180 | 240 | 730 | 912 | 50 |

Each rule faced 180 alarms and 780 ordinary readings. The alarm deadline runs from scheduled release to sender acknowledgement after storage. The cutoff is 24 seconds after trial start. The receiver can commit a reading whose acknowledgement is missing at cutoff. Pending readings therefore overlap with stored readings. Five extra copies were recorded separately.

## Protocol

Two 4 GB Pi 4 boards ran 12 blocks of six trials each. Every rule appeared twice in each ordinal position. Seed 8100 fixed the order. The sender generated the same 80-sample synthetic pump trace in each trial, with a six-second application disconnect at second 5 and status unavailable from second 14 to 15. The source emitted four readings per second. A five-credit simulated buffer gained one credit per 250 ms outside the outage. Every attempt spent a credit. The reserve protects the last two credits until second 20. Reserve only serves the oldest eligible sample, allowing alarms to bypass a blocked queue. Weighted round robin permits three alarm attempts before a waiting routine sample. Earliest deadline uses two seconds for alarms and five for other samples.

The boards exchanged real MQTT messages via the existing tunnel and broker. They shared one hotspot. They ran sequentially, with varying network delays. No optical QKD devices or post-5G radio equipment participated. The [separate simulations and Linux controls](controlled-followup.md) answer different questions.

## Integrity and interpretation

The check trial was excluded. All 149 files from the main run matched board-side SHA-256 digests. The analysis checked source versions, order, queue decisions, payloads, database integrity, budgets, ACKs and pending records. The 5,760 scheduled samples yielded 5,412 distinct confirmations, 348 pending and 5,418 unique receipts. Six stored samples were still pending. Five timeouts occurred. The 5,415 ACK events included three repeated confirmations. All had valid four-timestamp intervals with a median width of 59.02 ms. This bounds clock offset under stable-clock assumptions and does not measure one-way latency.

Maximum observed scheduling lag was 51.77 ms. Peak sampled process RSS was 29.34 MiB on A and 27.79 MiB on B. Peak sampled temperatures were 56.97 and 59.89 °C. No firmware flags appeared in trial samples. These snapshots exclude other processes and can miss brief peaks.

The primary reserve-versus-priority effect was zero in all 12 blocks. A bootstrap interval of [0, 0] reflects the ceiling of this particular trace. It does not demonstrate equivalence. The secondary paired tests enumerate all 4,096 sign flips and apply Holm adjustment across six contrasts. Symmetry and block independence are assumptions. Repeating one synthetic trace on one pair of devices limits generalization. The earlier [three-rule study](ablation-results.md) had more timeouts under priority and showed a larger reserve benefit. Keep both results. A defensible finding is that the earlier gain did not replicate at the primary deadline.

## Stability and monitoring overhead

The [24-hour observation](../evidence/factorial/observer-hours.csv) ended on 25 December at 00:18:59 CET before this study. Both observers recorded all 8,640 scheduled checks. The HTTP API responded and the dashboard reported the MQTT broker connected at every check. A saw 8,297 fresh readings and B saw 8,492. The same dashboard was sampled from two paths, so the results are correlated. Both observed a stale reading in 132 matching slots. These are sampled states, not proof of continuous uptime or packet delivery. No restart or thermal flag was observed.

A separate disposable recorder on Pi B restarted once after an injected worker crash. The original committed evidence survived and resubmitting its ID retained the interrupted state. Command-to-readiness took 4.377 seconds including Docker and polling. [Four matched pairs](../evidence/factorial/recorder-cost.csv) contributed 96 successful probes and 400 raw CPU and memory snapshots. With optional resources enabled, the median paired change was +0.04085 percentage points of one CPU core, 0 MiB of sampled peak RSS and +687 bytes of compact JSON per 12 probes. CPU differences had both signs. The board did not expose cgroup memory measurements. The external process sampler measured RSS independently. Four pairs cannot establish negligible overhead.

## Recount

To check the shared aggregate files without either Pi, run `python evidence/factorial/recount.py` with Python 3.11 or newer. This checks internal consistency only. Open `factorial.html` in a browser to explore deadlines.


Follow the [board protocol](controlled-followup.md#two-board-protocol) and place closed sender and receiver folders together. From the project root run the following with a new destination.

~~~sh
python -m lab.factorial_report run-data/study9/full run-data/recount9 --seed 8100
python -m lab.verification run-data/soak-20261224-final run-data/study9/cost run-data/recount9
~~~

The first command requires the matching source revision and raw board archives. The second requires the separate observation and disposable recorder evidence. Public-format tables exclude run identifiers, IP addresses, credentials and raw device logs.
