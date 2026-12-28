## Durable delivery experiment
From the repository root with Python, paho-mqtt 2.2.0 and Mosquitto 2.x on PATH run `python -m lab.delivery_smoke`. Uses a temporary loopback broker and disposable synthetic messages. Output columns are fault, policy, issued, unique stored, application-confirmed, extra stored copies observed at ingestion. The last column counts duplicate arrivals, not additional database rows.

For separate processes run `python -m lab.delivery receiver durable UUID receiver.db` then `python -m lab.delivery sender durable UUID sender.db` with the same fresh UUID after READY. Repeat with clean and persistent. Receiver defaults to 90 seconds, publisher to 200 events 100 ms apart with a 10 s recovery window. Start a dedicated broker on loopback port 18883, tunnel from the other board via authenticated SSH. Keep private. No production topics, direct public listeners or real keys.

All modes use QoS 1, record issued IDs and acknowledge after SQLite commit. Only persistent and durable reuse broker subscriber sessions. Only durable retries unconfirmed records from disk, up to 64 per pass. Reuse the same sender database and UUID to resume, noting a restart also issues a new batch. Use separate files per role, run and policy. Application acknowledgements can be lost. Reconcile both databases after stopping the clients. Attempts count scheduling decisions including offline attempts. Do not infer wire traffic. Clock timestamps across hosts require an offset bound.

The local test interrupts a pre-subscribed receiver and separately holds an exclusive database lock. Timing-sensitive checks are pilot diagnostics. Validate fault activation, retain unsuccessful runs and report recovery independently of broker delivery. Results do not establish hardware performance.

### Recovery after cutoff

The [physical study protocol](paired-protocol.md) specifies how the paired Linux campaign differs from this short smoke test. Use `python -m lab.delivery_trace sender.jsonl receiver.jsonl trace.csv` to export relative issuance and confirmation times without wall-clock details.

To test recovery with the original measurements frozen, stop writers first. Start a fresh isolated broker and use a private loopback tunnel on port 19883. Select the matching durable receiver and sender ledgers by trial UUID. Start the receiver first, then the sender as soon as the receiver prints READY.

```sh
python -m lab.recovery_copy receiver "$RX_SOURCE" rx-copy.db "$TRIAL_UUID"
python -m lab.recovery_copy sender "$TX_SOURCE" tx-copy.db "$TRIAL_UUID"
```

The helper checks the source metadata, reads through SQLite backup, refuses an existing output file and issues zero new IDs. It replays pending records on the copies only. The standalone receiver runs for eight seconds and sender waits four seconds. Keep pre-cutoff and replay results separate.
See the [physical results](paired-results.md) for the separate paired campaign.
