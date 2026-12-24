# Controlled follow-up to the two-board study

24 December 2026. Read with the [original audit](scientific-audit.md). These new results separate a synthetic comparison, a Linux bench, a public hydraulic test rig and an interim Pi observation.

## Does reservation add value once alarms have priority?

Across 32 synthetic seed blocks, reservation increased the mean fraction of alarms acknowledged within two seconds by **2.17 percentage points** over priority alone. The 95% percentile bootstrap interval across seeds was +1.52 to +2.87 points. In 27 seeds the mean increased and in five it tied. Ordinary confirmations by the cutoff fell by **5.60 points**. Favor priority alone when that trade-off is unacceptable.

| Scheduling rule | Alarms confirmed within 2 s | Ordinary confirmed by run end |
| --- | ---: | ---: |
| FIFO | 36.33% | 80.72% |
| Priority | 80.91% | 78.62% |
| Reserve only | 69.15% | 74.57% |
| Priority with reserve | 83.08% | 73.02% |
| Earliest deadline first | 47.36% | 79.96% |
| Weighted round robin | 77.74% | 78.62% |

Each cell averages condition-level shares equally. The four factorial arms give an interaction of −30.64 points. Priority and reservation partly substitute for each other. Reserve-only bypasses blocked ordinary work and serves the oldest eligible sample. Strict FIFO would block alarms behind an ineligible head. The reserve holds two of five credits until second 20. EDF uses 2 s for alarms and 5 s for ordinary messages. WRR allows three alarm attempts before an ordinary attempt if available.

The design was committed locally before the first simulation. The exploratory 2 s deadline follows the earlier pilot, with sensitivity from 0.1 to 8 s. The [ETSI process monitoring examples](https://www.etsi.org/deliver/etsi_ts/122100_122199/122104/18.04.00_60/ts_122104v180400p.pdf) concern different timing endpoints. Application ACK times include queueing, retries and storage. No industrial compliance is implied.

Each seed crosses 2, 4 and 6 samples/s with 3, 4, 6 or modeled credits/s, outages of 0, 3 or 6 s, two network conditions and six policies. Each seed and rate fixes 1–4 generated bursts of up to seven samples, possibly overlapping or truncated. The network is either 40 ms round trip or uniform integer 15–220 ms with independent 5% request and ACK loss. Matching is by seed, sample and attempt. The primary metric uses scheduled release to sender ACK, including unconfirmed alarms as misses. The simulated model renews in whole-second batches. The earlier physical fixture renews one credit per 250 ms. Raw event tuples contain sequence, send, modeled storage and ACK times in ms. Null indicates loss and events beyond 24 s are censored.

The paired analysis uses 10,000 seed bootstrap draws and 20,000 sign flips with Holm correction across six contrasts. The primary adjusted p was 0.00030 under the sign-symmetry assumption. This describes the specified synthetic distribution only. Seeds do not represent independent industrial sites. Both runs reproduced the trial counts, optical traces, forecasts and effects byte for byte.

## Two optical models

The scheduling scenario samples pulse clicks on illustrative 15 and 40 km hops with 0.2 dB/km loss, 2 ± 1 dB additional loss, 200,000 pulses/s, mean 0.45 photons, detector efficiency 0.18 and dark-click probability 0.00001. Random basis matching and simulated errors produce sifted counts. Each 256 matched bits at the bottleneck adds one abstract credit.

Separately, SeQUeNCe 1.3.1 simulates polarization BB84 with default devices and 0.2 dB/km fiber. Ten seeds each requested up to eight 256-bit sifted blocks per 2 ms. At 5, 15 and 40 km the simulator returned 80, 80 and 20 blocks out of 80, with median time to first block 0.253, 0.567 and 1.480 ms. Short links hit the ceiling. Node seeds alone failed to reproduce the first attempt. Explicit timeline seeding produced identical outputs twice. No keys are exported. Neither model validates a secure key rate, trusted relay or physical KME.

## Linux checks

Two runs used real MQTT, SQLite and an isolated netem loopback with 10 ms configured delay per traversal. Each replayed the same shuffled six-arm order. Priority, WRR and priority with reserve each confirmed 15/15 alarms on time in both runs. FIFO and EDF scored 0/15 twice. Reserve alone scored 14 then 15. Priority confirmed 61 ordinary messages per run and the combined policy 59. There were no application timeouts. This reproduces the no-timeout tie in the original diagnostic subset.

Nine of twelve WSL MQTT runs had wall-clock durations 0.55–0.78 s shorter than monotonic durations. The 50 ms warning flag is diagnostic. Deadlines use monotonic elapsed time. Avoid absolute timing claims. An initial loopback check also failed its clock assertion. The revised check retains clock flags and measures elapsed time separately. Both subsequent sets of 144 UDP probes had zero flagged intervals. The separate short timestamp smoke test returned eight bounded ACKs out of eight.

Five SIGKILL repetitions per stage per run exercised the SQLite worker before insert, before commit, after commit, after local ACK validation and after outbox deletion. All 50 recoveries retained one logical record after any necessary replay. These are local process crashes, with no wire-level ACK or power loss. For 12 paired sets of 800 receipt writes per run, enabling process sampling every ten writes increased median CPU time by 15.1 then 10.5 ms. Median elapsed differences were +11.3 then −1.1 ms. The latter is inconclusive. Process RSS snapshots share interpreter history. This does not quantify whole-dashboard cost.

## Independent forecasting check

[UCI Condition Monitoring of Hydraulic Systems](https://archive.ics.uci.edu/dataset/447/condition+monitoring+of+hydraulic+systems), Helwig, Pignanelli and Schütze, CC BY 4.0. VS1 vibration sampled at 1 Hz. Three nonoverlapping 20 s windows per cycle use ten past values to predict the sixth second after the last input. File-order training uses zero-based cycles 0–1322, validation 1324–1763 and testing 1765–2204. Two boundary cycles are excluded. This split cannot establish transfer across machines.

| Model | Holdout MAE, mm/s | RMSE, mm/s |
| --- | ---: | ---: |
| Carry forward | 0.03808 | 0.05090 |
| Ten-sample mean | 0.03807 | 0.04434 |
| Linear trend | 0.04826 | 0.06804 |
| Ridge | 0.03723 | 0.04324 |
| Gradient boosting | 0.04682 | 0.05976 |

Only one of 1,320 targets reached the training 90th percentile and all models missed it. Trend raised 18 false positives. This is a forecasting comparison only. The data cannot support a reliable rare-event or maintenance claim.

## Interim observer check

The first 4,555 slots on each Pi had successful HTTP checks. Within 15 s after a publisher unknown transition for the same sequence, 342/343 stale checks on A and 147/148 on B matched. Fresh checks also matched 2,740/4,212 and 2,993/4,407 respectively. This exploratory timestamp association is sensitive to polling phase and board clock differences. The old journal omits error details and logs transitions only. The cause remains unresolved.

## Reproduction on Linux

Use Python 3.12 with iproute2, util-linux, unprivileged user/network namespaces and netem available. Install dependencies in a dedicated environment. Use a fresh output directory for each run.

~~~sh
python -m pip install -r lab/requirements-campaign.txt
python -m lab.reproduce run run-data/followup/new-run
python -m lab.reproduce verify run-data/followup/new-run
python -m lab.optical_check run-data/followup/new-optical.jsonl
~~~

Archive hashes detect changes against independently retained digests. The ZIP is created exclusively and marked read-only. This is local tamper evidence without signatures or write-once storage. Timing and overhead are machine dependent. The runner saves source snapshots and environment versions. It checks ACKs against SQLite IDs and simulated counts against event logs. It does not certify external measurements.

## Two-board protocol

Keep the replacement observation intact. For a separate physical experiment use the dedicated MQTT tunnel and isolated study broker as in the previous ablation. With the new files installed on both boards, run the receiver first, then the sender. Provide a fresh output directory on each. Use matching seeds on both boards, change the seed across days and stop the receiver gracefully after the sender exits.

~~~sh
python -m lab.ablation receiver study-factorial-b --factorial --seed 8100
python -m lab.ablation sender study-factorial-a --factorial --seed 8100
~~~

This runs 12 position-balanced blocks of six arms under the fixed Pi workload. Use --smoke on both sides for a single readiness run. Four timestamps per ACK bound receiver minus sender clock offset by [t3−t4, t2−t1] subject to stable clocks. The interval includes path asymmetry. Do not infer one-way latency. The updated soak records analogous bounds. The recorder check now retains individual CPU/RSS samples. The live publisher records gate outcome and MQTT return code, avoids idle connection reuse and retries a transient read once. Only an explicit idle response permits publication. These changes have not been deployed into the ongoing observation.
