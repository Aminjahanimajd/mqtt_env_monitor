const element = (id) => document.getElementById(id);
const timeFormatter = new Intl.DateTimeFormat("en-GB", { timeStyle: "medium" });
const timeLabel = (timestamp) => timeFormatter.format(new Date(timestamp));
const buttons = [...document.querySelectorAll("button[data-mode]")];

const sensorStates = {
  waiting: ["Waiting", "neutral"],
  fresh: ["Live", "ok"],
  stale: ["Stale", "warn"],
};

const qkdStates = {
  checking: ["Checking", "neutral"],
  healthy: ["Healthy", "ok"],
  low_keys: ["Low keys", "warn"],
  empty: ["Empty reserve", "warn"],
  unavailable: ["Unavailable", "error"],
};

function setText(id, value) {
  const node = element(id);
  if (node.textContent !== value) node.textContent = value;
}

function setBadge(id, [label, tone]) {
  setText(id, label);
  element(id).dataset.tone = tone;
}

const chart = element("temperature-chart");
let chartReadings = [];
let chartStaleAfterMs = 0;

function drawChart() {
  const { width, height } = chart.getBoundingClientRect();
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  chart.width = Math.round(width * ratio);
  chart.height = Math.round(height * ratio);
  const ctx = chart.getContext("2d");
  ctx.scale(ratio, ratio);

  const readings = chartReadings.slice(-24);
  element("chart-empty").hidden = readings.length > 0;
  if (readings.length === 0) {
    chart.setAttribute("aria-label", "Waiting for temperature readings");
    return;
  }

  const left = 39;
  const right = width - 15;
  const top = 13;
  const bottom = height - 23;
  const temps = readings.map((row) => row.temperature_c);
  const times = readings.map((row) => new Date(row.received_at).getTime());
  const cpu = readings[0].stream_id?.startsWith("cpu-");
  const min = cpu ? Math.floor(Math.min(...temps) - 2) : Math.min(16, Math.floor(Math.min(...temps) - 1));
  const max = cpu ? Math.ceil(Math.max(...temps) + 2) : Math.max(32, Math.ceil(Math.max(...temps) + 1));
  const timeSpan = times.at(-1) - times[0];
  const x = (index) => timeSpan ? left + (times[index] - times[0]) * (right - left) / timeSpan : left;
  const y = (temperature) => bottom - (temperature - min) * (bottom - top) / (max - min);

  ctx.font = '11px "Segoe UI", sans-serif';
  for (const value of [min, (min + max) / 2, max]) {
    const pos = y(value);
    ctx.fillStyle = "#a9b8ca";
    ctx.fillText(value.toFixed(0) + "°", 9, pos + 4);
    ctx.strokeStyle = "#293949";
    ctx.beginPath();
    ctx.moveTo(left, pos);
    ctx.lineTo(right, pos);
    ctx.stroke();
  }

  ctx.fillStyle = "#a9b8ca";
  ctx.fillText(timeLabel(readings[0].received_at), left, height - 6);
  if (timeSpan && width >= 180) {
    const last = timeLabel(readings.at(-1).received_at);
    ctx.fillText(last, right - ctx.measureText(last).width, height - 6);
  }

  let gapCount = 0;
  ctx.beginPath();
  ctx.moveTo(x(0), y(temps[0]));
  for (let i = 1; i < readings.length; i += 1) {
    const previous = readings[i - 1];
    const current = readings[i];
    const sequenceBreak = Number.isInteger(previous.sequence) && Number.isInteger(current.sequence)
      && current.sequence !== previous.sequence + 1;
    if (times[i] - times[i - 1] >= chartStaleAfterMs || current.stream_id !== previous.stream_id || sequenceBreak) {
      gapCount += 1;
      ctx.moveTo(x(i), y(temps[i]));
    } else {
      ctx.lineTo(x(i), y(temps[i]));
    }
  }
  ctx.strokeStyle = "#65e1be";
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.fillStyle = "#65e1be";
  for (let i = 0; i < readings.length; i += 1) {
    ctx.beginPath();
    ctx.arc(x(i), y(temps[i]), i === readings.length - 1 ? 3.75 : 2, 0, Math.PI * 2);
    ctx.fill();
  }
  const samples = readings.length === 1 ? "1 reading" : readings.length + " readings";
  const gaps = gapCount === 1 ? "1 gap" : gapCount + " gaps";
  chart.setAttribute("aria-label", `Temperature history with ${samples} and ${gaps}`);
}

new ResizeObserver(drawChart).observe(chart.parentElement);

function renderSensor(sensor) {
  if (sensor.has_study && !checkingStability) { checkingStability = true; readStability(); }
  element("factorial-link").hidden = !sensor.has_factorial;
  element("study-link").hidden = !sensor.has_study;
  element("results-link").hidden = !sensor.has_results;
  const cpu = sensor.source === "pi-a-cpu";
  setText("demo-label", cpu ? "Pi A live sensor · QKD simulated" : "Local simulation");
  setText("telemetry-heading", cpu ? "Pi A · CPU temperature" : "IoT telemetry");
  setText("sensor-topic", cpu ? "MQTT / live/pi-a/cpu · every 5 s" : "MQTT / sensor/temperature");
  setText("source-note", cpu
    ? "CPU temperature comes from Pi A. QKD status is simulated. Times are local."
    : "Temperature readings and QKD status are simulated. Times are displayed in your local timezone.");
  setBadge("sensor-badge", sensorStates[sensor.state]);
  setText("broker-state", "MQTT " + sensor.broker_state);
  const latest = sensor.latest;
  setText("temperature", latest ? latest.temperature_c.toFixed(1) : "—");
  setText("sensor-time", latest ? "Received at " + timeLabel(latest.received_at) : "Waiting for the first reading.");
  if (cpu && sensor.gate !== "idle") {
    const active = sensor.gate === "paused";
    setBadge("sensor-badge", active ? ["Paused", "neutral"] : ["Unknown", "warn"]);
    setText("sensor-time", (active ? "Experiment running" : "Recorder status unavailable") +
      (latest ? " · Last received " + timeLabel(latest.received_at) : ""));
  }
  const count = Math.min(sensor.history.length, 24);
  setText("sample-count", count + (count === 1 ? " reading shown" : " readings shown"));
  chartReadings = sensor.history;
  chartStaleAfterMs = sensor.stale_after_seconds * 1000;
  drawChart();
}

function renderQkd(qkd) {
  setBadge("qkd-badge", qkdStates[qkd.state]);
  const keys = qkd.keys;
  const progress = element("key-capacity");
  progress.dataset.stale = String(qkd.key_data_stale);

  if (keys) {
    progress.max = keys.max_key_count;
    progress.value = keys.stored_key_count;
    setText("key-count", String(keys.stored_key_count));
    setText("capacity-label", keys.stored_key_count + " / " + keys.max_key_count);
    const label = qkd.key_data_stale ? "Stale · last seen " : "Last successful probe at ";
    setText("qkd-time", label + timeLabel(qkd.last_success_at));
  } else {
    progress.value = 0;
    setText("key-count", "—");
    setText("capacity-label", "—");
    setText("qkd-time", "Waiting for the first successful probe.");
  }
  setText("probe-time", qkd.response_ms === null ? "—" : qkd.response_ms.toFixed(1) + " ms");
  const recovery = qkd.last_recovery_seconds;
  setText("recovery-time", recovery === null ? "—" : recovery.toFixed(2) + " s");
  setText("threshold", "Low below " + qkd.low_keys_threshold + " keys");
  setText("last-probe", qkd.last_checked_at ? "Checked " + timeLabel(qkd.last_checked_at) : "No probe yet");
}

let newestEvent = null;
const emptyEventRow = element("event-rows").firstElementChild;

function renderEvents(events) {
  const newest = events[0]?.recorded_at ?? null;
  if (newestEvent === newest) return;
  newestEvent = newest;
  if (newest === null) {
    element("event-rows").replaceChildren(emptyEventRow);
    return;
  }
  const rows = events.map((event) => {
    const row = document.createElement("tr");
    let detail = "Status probe failed";
    if (event.recovery_seconds !== null) {
      detail = "Recovered after " + event.recovery_seconds.toFixed(2) + " s";
    } else if (event.stored_key_count !== null) {
      detail = event.stored_key_count + " keys available";
    }
    for (const value of [timeLabel(event.recorded_at), qkdStates[event.state][0], detail]) {
      row.insertCell().textContent = value;
    }
    return row;
  });
  element("event-rows").replaceChildren(...rows);
}

let apiOnline = false;
let settingScenario = false;
let expectedState = null;

function refreshButtons() {
  buttons.forEach((button) => { button.disabled = !apiOnline || settingScenario; });
}

function setFeedback(message, isError = false) {
  setText("demo-feedback", message);
  element("demo-feedback").dataset.error = String(isError);
}

async function refresh() {
  try {
    const response = await fetch("/api/overview", { cache: "no-store", signal: AbortSignal.timeout(3000) });
    if (!response.ok) throw new Error("Monitor request failed");
    const data = await response.json();
    renderSensor(data.sensor);
    renderQkd(data.qkd);
    renderEvents(data.events);
    if (data.qkd.state === expectedState) {
      setFeedback("Observed: " + qkdStates[expectedState][0] + ".");
      expectedState = null;
    }
    apiOnline = true;
    setText("connection", "Monitor live");
    element("connection").dataset.state = "online";
  } catch {
    apiOnline = false;
    setText("connection", "Monitor offline");
    element("connection").dataset.state = "offline";
    setBadge("sensor-badge", ["Unknown", "warn"]);
    setBadge("qkd-badge", ["Unknown", "warn"]);
    setText("broker-state", "MQTT state unknown");
    element("key-capacity").dataset.stale = "true";
  } finally {
    refreshButtons();
    window.setTimeout(refresh, 1000);
  }
}

for (const button of buttons) {
  button.addEventListener("click", async () => {
    const mode = button.dataset.mode;
    settingScenario = true;
    expectedState = null;
    refreshButtons();
    setFeedback("Changing scenario…");
    try {
      const response = await fetch("/api/demo/scenario", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode }),
        signal: AbortSignal.timeout(3000),
      });
      if (!response.ok) throw new Error("Scenario request failed");
      expectedState = mode === "outage" ? "unavailable" : mode;
      setFeedback("Scenario set. Waiting for the next probe.");
    } catch {
      setFeedback("Could not change the scenario. Check that qkd-mock is running.", true);
    } finally {
      settingScenario = false;
      refreshButtons();
    }
  });
}

let checkingStability = false;
refresh();

async function readStability() {
  const panel = element("soak");
  try {
    const response = await fetch("/static/observations/receiver.json", {
      cache:"no-store", signal:AbortSignal.timeout(3500)
    });
    if (!response.ok) throw Error("No stability checkpoint");
    const s = await response.json();
    if (![s.due,s.planned,s.api_ok,s.fresh_connected,s.missed_slots,s.recorded].every(Number.isSafeInteger) ||
        s.due < 0 || s.planned <= 0 || s.due > s.planned ||
        s.recorded + s.missed_slots !== s.due || !Number.isFinite(s.updated_epoch)) throw Error("Bad checkpoint");
    panel.hidden = false;
    const stale = Date.now()/1000 - s.updated_epoch > 100;
    const badge = s.window_ended ? ["Window ended", "neutral"] :
      stale ? ["Stale checkpoint","warn"] : ["Collecting", "ok"];
    setBadge("soak-state", badge);
    const date = t => new Date(t*1000).toLocaleString();
    setText("soak-window", date(s.start_epoch) + " – " + date(s.end_epoch) + " · One check every 10 seconds");
    const bar = element("soak-progress");
    bar.max = s.planned;
    bar.value = s.due;
    setText("soak-ok", s.api_ok + " / " + s.due);
    setText("soak-fresh", s.fresh_connected + " / " + s.due);
    setText("soak-missed", String(s.missed_slots));
    setText("soak-updated", "Checkpoint " + date(s.updated_epoch) + " · " + s.due + " of " + s.planned);
  } catch {
    if (!panel.hidden) setBadge("soak-state",["Checkpoint unavailable","warn"]);
  } finally {
    setTimeout(readStability, 30000);
  }
}
