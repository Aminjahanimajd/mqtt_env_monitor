# Live Pi CPU temperature

Pi A reads the Linux CPU thermal zone in millidegrees Celsius every five seconds when idle. Pi B displays this on the live monitor. The workbench keeps its own synthetic input topic. QKD remains simulated.

| Path | Topic | Consumer |
|---|---|---|
| Physical CPU | live/pi-a/cpu | Live monitor with PI_CPU_LIVE=1 |
| Experiment | sensor/temperature | Recorder and default demo monitor |

The live publisher checks /api/live-state before each sample. It skips publication when a run is active or the API cannot confirm idle status. The next check is up to five seconds later under normal conditions. A run can start between the check and publish. Separate topics prevent cross-contamination even then. The UI shows the last received value during a pause. Freshness uses reception time. History is in RAM and capped at 60 readings.

## Existing lab deployment

The live deployment overlays the original kit. On B copy dashboard/main.py, dashboard/monitor.py, dashboard/static/index.html, dashboard/static/dashboard.js and lab/compose.live.yml from the repository into the matching paths inside ~/phoqus/pi-b. After starting the base kit, use the following command to enable or restore the live dashboard. Keep both host ports on loopback.

```sh
cd ~/phoqus/pi-b
sudo env MQTT_PORT=28883 DASHBOARD_PORT=28000 docker compose -p phoqpi \
  -f docker-compose.yml -f compose.lab.yml -f lab/compose.arm64.yml \
  -f lab/compose.live.yml --profile demo up -d --no-build --pull never
```

On A copy lab/live_cpu.py to ~/phoqus/pi-a/lab and both lab/*.service files to ~/.config/systemd/user. The existing lab setup uses ~/phoqus/tunnel as a dedicated SSH key, ~/phoqus/hosts for the verified receiver host key and ~/phoqus/receiver.env with RECEIVER=user@receiver. These machine-specific files stay outside Git. B restricts this key by sender IP and forwarding destinations. Verify both IPs if the hotspot changes leases. Avoid running a second SSH forward on the same ports.

```sh
systemctl --user daemon-reload
systemctl --user enable --now phoqus-tunnel.service phoqus-live.service
systemctl --user status phoqus-tunnel.service phoqus-live.service
```

User lingering was enabled for amin on A so the units can survive logout. To stop the new services use `systemctl --user disable --now phoqus-live phoqus-tunnel`. Restore the base monitor by omitting the live overlay in the B command. Before returning equipment, restore the original linger setting with `loginctl disable-linger amin` and remove the experiment key authorization.

The laptop dashboard forward is session-specific. If it closes, use `ssh -NT -L 127.0.0.1:38000:127.0.0.1:28000 USER@PI_B` with the current login and verified receiver address. Open http://127.0.0.1:38000/ and refresh.

## Field check on 23 December

A separate 24-second normal run (7c009bf0-e0d2-43fc-bd75-13c79aacb0bf) recorded 21 of 21 experiment messages and 24 probes, with zero foreign receipts. The last pre-run CPU sequence was 3 at 12:04:06 local time. Sequence 4 arrived at 12:04:36. The dashboard displayed Paused and returned to Live. Both exports matched the independent laptop downloads. All 30 original matrix exports remained identical.
