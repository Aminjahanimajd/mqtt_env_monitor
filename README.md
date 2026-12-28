# Edge telemetry under interruption and simulated QKD key scarcity

[Broker and recorder failover experiments](docs/path-study.md) | [Two-board delivery and recovery experiments](docs/paired-results.md) | [Retry comparison across three revisions](docs/retry-validation.md)

What happens to urgent alarms when an edge device reconnects with a backlog? This Python and Docker Compose testbed pairs an MQTT publisher with an independent SQLite recorder, a FastAPI dashboard and a simulated Quantum Key Distribution (QKD) status service.

[Read the pump case and architecture](docs/pump-case.md) | [Compare policies by block](evidence/factorial/paired-deadlines.csv)

![Alarm confirmations and routine traffic in 72 physical trials](evidence/factorial/deadlines.svg)

Run `python evidence/rebuild.py` with Python 3.11+ to check the published figure and paired differences offline.

[Six-policy physical study](docs/physical-factorial.md) | [Trial-level evidence](evidence/factorial/trials.csv) | [Simulations and Linux controls](docs/controlled-followup.md)

**Latest physical result.** In 72 trials on two Raspberry Pi 4 boards, four scheduling rules tied at 180/180 alarms acknowledged within two seconds. Weighted round robin confirmed 730 ordinary readings by cutoff versus 708 for priority with a reserve. At a shorter exploratory deadline of 500 ms, the same rules confirmed 48 and 102 alarms respectively. These results depend on the workload and deadline.

[Scientific audit](docs/scientific-audit.md) · [Three-arm follow-up and operator guide](docs/two-pi-study.md) · [Initial two-board measurements](docs/physical-results.md) · [Original scheduling study](docs/resilience.md)

In the [36-trial follow-up](docs/ablation-results.md), FIFO confirmed 0/180 alarms within two seconds, priority alone confirmed 150/180, and adding a two-credit reserve confirmed 180/180. Priority improved all 12 blocks. Adding the reserve improved three blocks and tied in nine. FIFO stored the most total readings. Recount all 2,880 scheduled samples with `python lab/study_extract.py evidence/ablation`.

The [study kit](docs/two-pi-study.md) separates queue priority from the two-credit reserve. It also includes a disposable recorder restart test, paired monitoring-cost measurements, local Quantum Network Explorer imports and a bounded 24-hour stability observer.

**Original scheduling experiment.** With a limited simulated key budget, alarm-first scheduling confirmed 45 of 45 alarms within two seconds. First-in-first-out scheduling confirmed zero within that deadline but stored five more samples by the cutoff. The same 80-sample synthetic pump trace ran three times per policy and budget on two Raspberry Pi 4 boards.

| Limited budget, three trials each | Confirmed alarms within 2 s | Stored by cutoff | Queued |
|---|---:|---:|---:|
| Direct | 27/45 | 153/240 | 0 |
| Durable FIFO | 0/45 | 227/240 | 13 |
| Alarm first | 45/45 | 222/240 | 18 |

![Recorded comparison of alarm confirmations and total delivery by policy](docs/priority-results.png)

**Verify the numbers** with `python evidence/verify.py` from the repository root. This offline check requires Python 3.11+ and uses only the standard library. See [sample-level evidence](evidence/README.md), [experimental design and limitations](docs/resilience.md) and [monitoring fault tests](docs/physical-results.md).

The network, local storage and acknowledgments were measured on physical hardware. Key supply is a scheduling assumption. This project did not perform BB84, use QKD-derived keys or test an optical link. The short trials characterize one workload on one Wi-Fi hotspot.

## Architecture

```mermaid
flowchart LR
  A[Pi A · Python publisher] --> Q[SQLite outbox for buffered policies]
  Q --> B[Pi B · Mosquitto]
  A -->|Direct mode| B
  B --> R[Receiver · SQLite]
  R -->|Confirmation via MQTT| A
  B --> D[Live dashboard]
  S[Simulated QKD status] --> D
  D --> L[Laptop via SSH]
```

The live monitor and two experiment suites use separate MQTT topics. The basic demo below runs on one computer with a synthetic temperature source.

![Dashboard with live simulated temperature, QKD status, and an outage and recovery history](docs/dashboard-demo.png)

## Start the demo

The [priority scheduling study](docs/resilience.md) compares direct delivery, durable FIFO and alarm-first scheduling with two Raspberry Pis and simulated key budgets.

The [optional Pi A CPU monitor](docs/live-cpu.md) displays real temperature every five seconds and pauses during controlled experiments.

See the [physical Raspberry Pi results](docs/physical-results.md) for 15 measured trials using synthetic telemetry and simulated QKD status.

For the distributed experiment, see the [two-board setup, measurement protocol and rollback](docs/two-pi.md) and [laptop results with a two-minute demo](docs/laptop-results.md).

Requires Docker with the Compose plugin.

```sh
docker compose --profile demo up --build -d
```

Open **http://127.0.0.1:8000**. The first temperature reading usually appears within a few seconds. The MQTT broker and dashboard are published on loopback. The QKD simulator is on the Compose network.

### Experiment workbench

![A completed monitoring link experiment with 12 recorded probes, including four buffered during the interruption](docs/workbench-demo.png)

Open [the experiment workbench](http://127.0.0.1:8000/workbench) or follow **Experiment workbench** in the monitor header. Run **Monitoring link interruption**, then **QKD service interruption**, and compare their exports. This local demonstrator is designed around edge IoT and QKD service monitoring in the AI-PHOQUS role. All endpoint pairs and injected failures are simulated. The publisher sends synthetic readings through a real Mosquitto broker. [AI-PHOQUS work packages](https://www.ai-phoqus.eu/work-packages/)

1. Choose a scenario. In either view, **Customize run** lets you name it, select an Alice/Bob pair and duration, and choose whether to record temperatures and the recorder container's resource counters.
2. Switch to **Advanced** to set the probe interval and low-reserve threshold. Switching views keeps the draft. Starting a run freezes its settings and directs the separate recorder to probe the QKD fixture over HTTP. The four scenarios are normal operation, interrupted access to the recorder, service HTTP errors and low key reserve.
3. Use **Capture snapshot** during recording to save the last sensor observation, its timestamp, broker state and a reference to the most recent completed probe. **Cancel run** preserves the evidence already recorded. Closing the browser or restarting the dashboard allows the recorder to continue.
4. Inspect a saved run and export **JSON** for its recipe, sources, timing, completeness and raw observations, or **CSV** for event-level analysis. Rows carry UTC timestamps and elapsed seconds. Response times use the recorder's monotonic clock. A missing HTTP response differs from a recorded HTTP 503. Optical fibre health remains unknown in both cases.

In either view, **Reusable test recipe** imports a declarative JSON test or an earlier JSON run export into a draft. A recipe describes the simulated target and evidence requirements. Review its settings and press **Start run** to execute it. Advanced users can set a minimum MQTT receipt count. A completed run passes the capture test when it reaches that count and has an observation for every scheduled QKD probe. A QKD service error counts as an observed outcome. Interrupted and cancelled runs have incomplete capture tests. The validated recipe can also be downloaded or checked through `POST /api/recipes/validate`.

During the middle third of the monitoring-link scenario, the recorder rejects experiment evidence reads, exports and control requests with HTTP 503. It still probes the QKD simulator, consumes MQTT and commits evidence locally. After reconnection the dashboard reads back the stored interval. This exercises an application-level interruption on the local Docker network. During the service-interruption scenario, the QKD fixture itself returns HTTP 503 while the evidence channel remains available.

### Project files

![Guided preview of a replacement showing the file path, current and proposed size, Linux mode and confirmation controls](docs/project-files-demo.png)

Open [Project files](http://127.0.0.1:8000/workspace) to stage source files, small assets or a test recipe on the local Docker demo node. The dashboard owns the named volume `project-files`. Its contents survive dashboard replacement. Source files stay in storage. The workbench runs supported JSON experiment recipes after you review the imported settings and click **Start run**.

1. Select the local file and choose its relative destination, such as `recipes/continuity.json`. Both views let you choose whether the file should be executable on Linux.
2. Select **Preview change**. Review the destination, size and proposed permissions, then select **Apply change**. Advanced view adds SHA-256 verification and six exact Linux modes from `0600` to `0755`. Switching views preserves the draft and its effective permissions.
3. Use the stored file's actions to download it, change permissions, or review and confirm removal. For JSON, **Open in workbench** checks the recipe before filling in a draft. For a first run, try a file containing `{"name":"Continuity check","pair":"B","scenario":"normal","duration":12}`.

The local demo accepts up to 128 files, 1 MiB per file, with four concurrent uploads and a 30-second upload deadline per dashboard worker. Previews and applies recheck the selected file. If another edit wins, the later conflicting save returns HTTP 409 and preserves the winning contents. Paths are relative to the project volume. Regular files and directories are supported.

### Interpreting recorded evidence

The recorder stores runs in SQLite on the named Compose volume `experiment-records`. Restarting the recorder preserves committed rows and marks any unfinished run as interrupted. One recorder accepts one active job, lists the latest 100 runs, and caps its archive at 500. Keep the run ID or export for older experiments. An explicit `DELETE /api/runs/{run_id}` removes a finished run. Ordinary `docker compose down` preserves the volume. Cache and sample limits apply to this local single-node demo.

Source sequence numbers identify gaps between the first and last observed numbers for each publisher session. Edge-of-run losses require a separate publisher log. Optional cgroup v2 counters report cumulative CPU microseconds and current memory bytes visible to the recorder container, with null values on unsupported systems.

MQTT rows in new JSON and CSV exports include `received_elapsed_s`, measured when the recorder receives a message. The separate `elapsed_s` is sampled when the recorder writes the observation. Older runs retain their original timing fields. During a failure to commit the final run state, the recorder retains the run slot and retries every five seconds. The browser paginates raw evidence in groups of 100.

Run the end-to-end check with the demo running. It records four 12-second scenarios, exercises duplicate start requests and manual capture, checks the interruption/recovery evidence, and validates both export formats. The test leaves the four runs in the archive for inspection.

```sh
python tests/smoke_workbench.py
```

If port 1883 or 8000 is already in use, set `MQTT_PORT` or `DASHBOARD_PORT` before running Compose. For example, in PowerShell:

```powershell
$env:MQTT_PORT = "18883"
$env:DASHBOARD_PORT = "8080"
docker compose --profile demo up --build -d
```

With the example settings, open **http://127.0.0.1:8080**.

## Two-minute walkthrough

1. Check that the temperature chart is updating and the QKD service shows **Healthy**.
2. Choose **Low keys**. The service still responds, and the simulated key count falls below the demonstration threshold.
3. Choose **Simulate outage**. The service status becomes **Unavailable**, and the previous key count is marked stale. MQTT readings continue to arrive.
4. Choose **Healthy** to restore the service. The event log records the observed recovery, and **Export CSV** downloads the transitions for analysis.

To demonstrate a connection failure rather than the mock's HTTP 503 response, stop and restart the simulator container:

```sh
docker compose --profile demo stop qkd-mock
docker compose --profile demo start qkd-mock
```

Wait for the dashboard to show **Unavailable** before starting it again. The restarted simulator defaults to **Healthy**.

## Data and API

- `sensor-demo` runs the existing Python publisher. Mosquitto delivers its generated `sensor/temperature` events to FastAPI, which records reception timestamps. A sensor value is stale after 10 seconds without a new valid reading.
- The dashboard probes the QKD mock approximately once a second. The status schema uses two fields from [ETSI GS QKD 014 V1.1.1](https://www.etsi.org/deliver/etsi_gs/QKD/001_099/014/01.01.01_60/gs_qkd014v010101p.pdf). The mock generates status counts only. It has no key-delivery operation or quantum-network connection.
- The observed outage interval is the time from the first failed probe after a successful probe to the next successful probe. It depends on the polling cadence. The response time is measured by the dashboard process for successful probes, including status parsing.
- The dashboard retains the latest 60 temperature readings and 60 QKD state transitions in memory. Export the event log before restarting the dashboard if you want to keep a session.
- The dashboard also exposes `GET /api/overview`, `GET /api/readings/latest`, `GET /api/events.csv`, and `PUT /api/demo/scenario`. Open **API docs** for the OpenAPI interface.

## Verify locally

```sh
python tests/smoke_demo.py
```

Use `--url http://127.0.0.1:8080` if you changed the dashboard port. The smoke check changes the mock scenario and restores **Healthy** when it finishes. For the monitor unit tests, install `dashboard/requirements.txt` in a Python 3.13 virtual environment, then run:

```sh
python -m unittest discover -s tests
```

The browser regression tests use Node, `playwright-core` and Chromium. Set `PLAYWRIGHT_MODULE` for a non-default module path and `BROWSER_CHANNEL` for an installed browser such as `msedge`. Run the following from the repository root. The final command needs the running Linux Compose demo and an available recorder. It stages a temporary file, changes its Linux permissions, starts a 12-second experiment and checks the exported observations.

```sh
node --test tests/monitor-browser.cjs tests/workbench-browser.cjs tests/workspace-browser.cjs
node --test tests/smoke_workspace.cjs
```

Shut down the demo with `docker compose --profile demo down`.

## Original database pipeline

`docker compose up -d` still starts the standalone broker. The original MQTT publisher emits both temperature and device-network data. The original subscriber writes temperature data to PostgreSQL and MongoDB and device-network data to Neo4j.

The database subscriber expects separately configured local databases. Set `PGPASSWORD` for the PostgreSQL account and `NEO4J_PASSWORD` for Neo4j. Install `python_app/requirements.txt`, then start `python python_app/mqtt_subscriber.py` and `python python_app/mqtt_publisher.py` in separate terminals. The demo profile runs independently of those databases.
