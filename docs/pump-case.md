# Which pump readings should a gateway send first?

**Decision for a small manufacturer.** A maintenance team wants abnormal vibration and temperature readings quickly after a disconnect. It also needs routine readings to reconstruct how the pump behaved. How much history should a gateway defer to bring alarms forward?

![Two separate data paths for the board trials and the monitoring demo](architecture.svg)

## Experiment

Two Raspberry Pi 4 boards exchanged MQTT messages over one hotspot. Each of 12 blocks used all six queue policies, with balanced positions. Each trial replayed the same 80 synthetic readings, including 15 alarms. The link was interrupted at the application layer for six seconds. A simulated credit budget restricted attempts. The alarm clock starts at scheduled release and stops when the sender sees a storage acknowledgement. Routine counts use a fixed cutoff 24 seconds after trial start.

![Counts and observed trial ranges for six queue policies](../evidence/factorial/deadlines.svg)

## Decision and cost

At **two seconds**, four policies confirmed 180/180 alarms each. Weighted round robin preserved the most routine confirmations among them, 730/780. FIFO confirmed 731 routine readings but missed the deadline for all 180 alarms.

At **500 ms**, priority with reserve confirmed 102/180 alarms versus 48/180 with weighted round robin. Across the [12 matched blocks](../evidence/factorial/paired-deadlines.csv), the former gained 2 to 5 early confirmations per block (median 5) and gave up 1 to 2 routine confirmations (median 2). All 12 blocks tied at two seconds. The 500 ms comparison is exploratory. Neither policy met every 500 ms deadline.

For this workload, I would pilot weighted round robin at two seconds. A plant requiring every alarm within 500 ms would need a different design and a new test. These results do not qualify a safety controller.

## What to verify before deployment

- Repeat across gateways, independent traces, radio conditions and longer outages. A missing ACK at cutoff need not mean a missing database row.
- Replace synthetic thresholds with maintenance criteria approved by the operator. Check the real gateway's retry, clock and resource limits.
- Validate the intended key manager's identity, transport and service behaviour separately. No optical channel, quantum hardware, key delivery or post-5G network was tested.

## Reproduce the comparison

From the repository root with Python 3.11 or later, run `python evidence/rebuild.py`. No installation, boards or network are needed. It checks the earlier sample study and the six-policy summary, then compares both exhibits against regenerated content. Use `python evidence/rebuild.py --write` to replace only the derived chart and paired table. The inputs are [trial aggregates](../evidence/factorial/trials.csv). This cannot authenticate the original boards or reconstruct packet traces.

[Full method and board rerun instructions](physical-factorial.md) | [Source for the scheduling fixture](../lab/resilience.py) | [Evidence checks](../evidence/factorial/recount.py)

## Simulated service check

Install the [dashboard dependencies](../dashboard/requirements.txt) in a virtual environment and run `python -m unittest discover -s tests -p test_status_contract.py`. The current live dashboard validates the 11 base fields from [ETSI GS QKD 014 V1.1.1, section 6.1](https://www.etsi.org/deliver/etsi_gs/QKD/001_099/014/01.01.01_60/gs_QKD014v010101p.pdf) at `GET /api/v1/keys/demo-peer/status`. It also checks the configured demo identities and size range. Optional extensions are ignored. A malformed status makes the last count stale. A valid zero count means empty. The mock returns a message for HTTP 503. The recorder's reduced fixtures are separate.

These checks were added after the board study. They cover a local status interface only. They do not establish ETSI conformance, client certificate authentication or vendor interoperability.
