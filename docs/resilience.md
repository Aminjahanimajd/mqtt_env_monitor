# Two-board priority scheduling experiment · 23 December 2026

**Question.** When a six-second publisher interruption creates a backlog, how many alarms can a receiver confirm within two seconds of the scheduled sample? Can we retain routine readings at the same time?

## What was measured

Two Raspberry Pi 4B boards with 4 GB each used MQTT QoS 1 through SSH on a 2.4 GHz phone hotspot. The publisher connected through loopback port 28883. A host process on Pi B subscribed to the same broker through its own loopback port. It stored samples in SQLite before acknowledging them. The original workbench used other topics. Its 30 archived exports still matched after this study.

Each row aggregates three 24-second runs. Each run produced 80 planned samples at four per second, including 15 alarm samples in two bursts. Policy order rotated. The profile order reversed for repeat two. There was no randomized selection of faults. The two-second deadline was selected for analysis and has no industrial certification.

| Credit capacity | Policy | Stored on B / 240 | Alarm ACK ≤2 s / 45 | Routine ACK ≤2 s / 195 | Pending on A |
|---|---|---:|---:|---:|---:|
| 100 | Direct | 153 | 27 | 126 | 0 |
| 100 | FIFO | 240 | 19 | 129 | 0 |
| 100 | Alarm first | 240 | 45 | 128 | 0 |
| 5 | Direct | 153 | 27 | 126 | 0 |
| 5 | FIFO | 227 | 0 | 60 | 13 |
| 5 | Alarm first | 222 | 45 | 60 | 18 |

With five credits, prioritizing alarms improved timeliness while reducing total delivery at cutoff. Direct mode skipped readings during outages, so its better routine timeliness in that condition came with omissions. The experiment changes both priority and reservation together. An ablation would be required to attribute the result to either mechanism alone. Alarm samples within one burst are correlated. Three repetitions support a demonstration, not production guarantees.

The direct policy has no application backlog. Buffered policies retain up to 256 samples in SQLite, allow one unconfirmed send at a time and retry after 0.8 s. The receiver deduplicates by trial and sequence, checking content against the synthetic trace. Confirmation time includes queueing, retry, transport, storage and return traffic on the sender's monotonic clock. The p95 statistic includes only confirmed messages. Recovery measures confirmation of a fresh sample scheduled after reconnect begins.

## What was simulated and why

- **QKD status.** The original dashboard returns two status fields with counts of 42 or 4 out of 64, or an HTTP error. It resembles a subset of [ETSI GS QKD 014 V1.1.1](https://www.etsi.org/deliver/etsi_gs/QKD/001_099/014/01.01.01_60/gs_qkd014v010101p.pdf). It has no real KME, credentials, key requests or optical measurements.
- **Supply.** A separate deterministic budget lets every policy encounter the same conditions. The counter starts full and accrues four credits/s with overflow discarded. From seconds 5–11, the MQTT publisher actually disconnects and simulated production stops. From 14–15 the simulated status is unknown so dispatch stops. Every dispatch consumes one credit. Alarm-first holds back two credits for alarms until second 20. The final four seconds allow draining. This is a scheduling cost, with no BB84 implementation, actual key use or QKD security claim. SSH independently protects the network hop.
- **Machine.** Synthetic pump temperature and vibration stand in for unavailable instrumentation. The alarm is a sustained condition. The frozen collector at 7b79ee5 used predetermined labels. The current equivalent two-reading rule reproduces the same trace digest. No physical machinery was faulted.
- **Forecast.** A separate offline exercise compares a rolling linear forecast with carrying the last measurement forward on 40 synthetic histories. It is not the online alarm policy. On gradual wear the trend reduced mean absolute error from 1.161 to 0.466 mm/s. Temporary rises made error worse (0.884 to 1.408) with 64 false warning windows. Sudden changes were poorly predicted. Windows overlap and the thresholds have no field validation.
- **Resources.** Process CPU, sampled RSS, host temperature, clock, free memory, disk, throttle flags and wireless counters were recorded on both boards. Traffic counters cover the whole interface. Database size after close excludes transient write-ahead logs. Peak sampled process RSS reached 26.46 MiB on A and 26.33 MiB on B. No sampled throttle flags were set. Host temperatures peaked at 52.58 and 57.94 °C.

## Restart and provenance

The sender completed 18 logs. After an SSH interruption the receiver had rebooted and Docker services needed restarting. Its cause is unknown. Original board archives rawA.tgz and rawB.tgz preserve the inputs. The working receiver snapshot used SQLite backup including committed WAL data. Integrity checks passed. Only 2,202 trailing NUL bytes beyond the last complete receiver resource CSV row were stripped from the analysis copy. Each measured run has at least 23 receiver resource samples.

At cutoff there were 1,235 unique stored readings, 31 pending and 174 skipped. A separate restart exercise used copies of all six pending databases and the receiver snapshot. With replenished simulated supply, all 31 were recovered. One deliberately ignored acknowledgment produced one duplicate attempt and no extra logical record. The final set of 1,266 unique records matched the union of the original receipts and queued payloads. This demonstrates explicit replay after process restart. Automatic crash recovery during an active run remains untested.

## Reproduce

Use the [two-Pi setup](two-pi.md), a dedicated idle broker, the same SSH forwards and Python environments with paho-mqtt installed on both boards. Keep the receiver separate from the workbench, run from the project root and use new directories. Stop the optional live service on A during measurement. Run B first, then A.

```sh
# Pi B
python -m lab.resilience receive receiver
# Pi A
systemctl --user stop phoqus-live
trap 'systemctl --user start phoqus-live' EXIT
python -m lab.resilience send sender --repeat 3
systemctl --user start phoqus-live
```

Terminate the receiver with SIGTERM after all sends. Copy both closed directories to a common parent. Checkpoint any outstanding SQLite WAL into a consistent snapshot before analysis. Run `python -m lab.report PARENT` there from the repository. Open report.html or copy it to dashboard/static/resilience.html on Pi B and append `-f lab/compose.results.yml` to the [live overlay](live-cpu.md) before the Compose command. Results are archived, not live forecasts.

For a separate replay, retain the original receiver process or open a copy of its database with `lab.resilience.receive` and a threading.Event. Run `python -m lab.replay COPY_OF_RUN.db --ignore-first-ack` on A with the original UUID filename and a disposable copy. The replay removes confirmed rows from that copy. Stop other publishers first. All MQTT test topics are under phoqus/bench/v1/.
