# IoT environmental monitor and QKD demo

A Docker Compose demo that shows MQTT temperature readings alongside simulated Quantum Key Distribution (QKD) service status. It shows how a monitor can distinguish low key availability from an unavailable status endpoint while IoT telemetry stays live.

![Dashboard with live simulated temperature, QKD status, and an outage and recovery history](docs/dashboard-demo.png)

## Start the demo

Requires Docker with the Compose plugin.

```sh
docker compose --profile demo up --build -d
```

Open **http://127.0.0.1:8000**. The first temperature reading usually appears within a few seconds. The MQTT broker and dashboard are published on loopback. The QKD simulator is on the Compose network.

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
