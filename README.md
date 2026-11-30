# IoT environmental monitor and QKD demo

A Docker Compose demo that shows MQTT temperature readings alongside simulated Quantum Key Distribution (QKD) service status. It shows how a monitor can distinguish low key availability from an unavailable status endpoint while IoT telemetry stays live.

![Dashboard with live simulated temperature, QKD status, and an outage and recovery history](docs/dashboard-demo.png)

## Start the demo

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

The recorder stores runs in SQLite on the named Compose volume `experiment-records`. Restarting the recorder preserves committed rows and marks any unfinished run as interrupted. One recorder accepts one active job, lists the latest 100 runs, and caps its archive at 500. Keep the run ID or export for older experiments. An explicit `DELETE /api/runs/{run_id}` removes a finished run. Ordinary `docker compose down` preserves the volume. Cache and sample limits apply to this local single-node demo.

Source sequence numbers identify gaps between the first and last observed numbers for each publisher session. Edge-of-run losses require a separate publisher log. Optional cgroup v2 counters report cumulative CPU microseconds and current memory bytes visible to the recorder container, with null values on unsupported systems.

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

Shut down the demo with `docker compose --profile demo down`.

## Original database pipeline

`docker compose up -d` still starts the standalone broker. The original MQTT publisher emits both temperature and device-network data. The original subscriber writes temperature data to PostgreSQL and MongoDB and device-network data to Neo4j.

The database subscriber expects separately configured local databases. Set `PGPASSWORD` for the PostgreSQL account and `NEO4J_PASSWORD` for Neo4j. Install `python_app/requirements.txt`, then start `python python_app/mqtt_subscriber.py` and `python python_app/mqtt_publisher.py` in separate terminals. The demo profile runs independently of those databases.
