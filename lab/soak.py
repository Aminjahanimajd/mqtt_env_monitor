"""Bounded observation of the live two-Pi dashboard, run independently on each board."""
import argparse
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import statistics
import subprocess
from time import time, monotonic, sleep, time_ns
from urllib.request import build_opener, ProxyHandler

HTTP = build_opener(ProxyHandler({}))
PERIOD = 10
URL = "http://127.0.0.1:28000/api/overview"


def clock_bounds(t1, pair, t4):
    if not isinstance(pair, list) or len(pair)!=2 or not all(type(t) is int for t in pair):
        return None
    t2,t3 = pair
    if t3<t2 or t4<t1 or t3-t4>t2-t1:
        return None
    return dict(stamps=[t1,t2,t3,t4], lower=t3-t4, upper=t2-t1)


def probe():
    start = monotonic()
    t1 = time_ns()
    try:
        with HTTP.open(URL, timeout=3) as response:
            data = json.loads(response.read(256*1024))
        bounds = clock_bounds(t1, data.get("clock_ns"), time_ns())
        s, q = data["sensor"], data["qkd"]
        if s.get("source") != "pi-a-cpu":
            return {"api":"wrong_source"}
        latest = s.get("latest") or {}
        return {"api":"ok", "clock_ns": bounds, "response_ms":round((monotonic()-start)*1000,1),
                "sensor":s["state"], "broker":s["broker_state"], "gate":s.get("gate"),
                "sequence":latest.get("sequence"), "stream":latest.get("stream_id"),
                "qkd":q["state"], "stale":q["key_data_stale"]}
    except (OSError, HTTPException, ValueError, TypeError, KeyError, AttributeError) as e:
        return {"api":type(e).__name__}


def hardware():
    try:
        temp = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text())/1000
    except (OSError, ValueError):
        temp = None
    try:
        flags = subprocess.check_output(["vcgencmd","get_throttled"], timeout=1,
                                        stderr=subprocess.DEVNULL).decode().strip()
    except (OSError, subprocess.SubprocessError):
        flags = None
    return dict(board_c=temp, throttle=flags,
                available_kib=next((int(s.split()[1]) for s in Path("/proc/meminfo").read_text().splitlines()
                                    if s.startswith("MemAvailable:")),None))


def summarize(db, now):
    start,slots = db.execute("SELECT start,slots FROM plan").fetchone()
    elapsed = max(0,now-start)
    due = min(slots, math.floor(elapsed/PERIOD)+1) if now>=start else 0
    count = ok = fresh = healthy = flags = unknown = repeated = 0
    latencies, temps, ram = [], [], []
    last = None
    for (body,) in db.execute("SELECT body FROM samples ORDER BY slot"):
        r = json.loads(body)
        count += 1
        if r["api"]=="ok":
            ok += 1
            latencies.append(r["response_ms"])
            fresh += int(r["sensor"]=="fresh" and r["broker"]=="connected")
            healthy += int(r["qkd"]=="healthy" and r["stale"] is False)
            reading = (r["stream"],r["sequence"])
            if reading == last and None not in reading:
                repeated += 1
            last = reading
        else:
            last = None
        if r["board_c"] is not None:
            temps.append(r["board_c"])
        if r["available_kib"] is not None:
            ram.append(r["available_kib"])
        unknown += int(r["throttle"] is None)
        flags += int(r["throttle"] not in (None,"throttled=0x0"))
    return dict(start_epoch=start, end_epoch=start+slots*PERIOD, updated_epoch=now,
                window_ended=elapsed>=slots*PERIOD, planned=slots, due=due,
                recorded=count, missed_slots=max(0,due-count), api_ok=ok,
                fresh_connected=fresh, simulated_healthy=healthy, unchanged_pairs=repeated,
                peak_c=max(temps,default=None), min_available_kib=min(ram,default=None),
                flagged_samples=flags, unknown_flags=unknown,
                median_ms=statistics.median(latencies) if latencies else None,
                p95_ms=sorted(latencies)[math.ceil(.95*ok)-1] if ok else None)


def run(root, slots, publish=None):
    root.mkdir(exist_ok=True)
    db = sqlite3.connect(root/"soak.db")
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS plan(id INTEGER PRIMARY KEY, start REAL, slots INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS samples(slot INTEGER PRIMARY KEY, epoch REAL, body TEXT)")
            db.execute("INSERT OR IGNORE INTO plan VALUES(1,?,?)",(time(),slots))
        start, original = db.execute("SELECT start,slots FROM plan").fetchone()
        if original != slots:
            raise ValueError("Choose a fresh directory for a different duration")
        previous = db.execute("SELECT coalesce(max(slot),-1) FROM samples").fetchone()[0]
        def checkpoint():
            tmp = root/"summary.tmp"
            tmp.write_text(json.dumps(summarize(db,time()),indent=2))
            os.replace(tmp,root/"summary.json")
            if publish:
                public_tmp = publish.with_suffix(".tmp")
                public_tmp.write_bytes((root/"summary.json").read_bytes())
                os.replace(public_tmp,publish)
        while True:
            now=time()
            if now < start-30:
                raise RuntimeError("Board clock moved backwards")
            slot=int((now-start)//PERIOD)
            if slot>=slots:
                break
            if slot<=previous:
                sleep(min(PERIOD,max(.05,start+(previous+1)*PERIOD-now)))
                continue
            if shutil.disk_usage(root).free < 128*1024*1024:
                raise OSError("Low free space")
            sample={**probe(),**hardware()}
            with db:
                db.execute("INSERT INTO samples VALUES(?,?,?)",(slot,now,json.dumps(sample)))
            previous=slot
            if slot%6==0:
                checkpoint()
        checkpoint()
    finally:
        db.close()


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--slots",type=int,default=8640)
    parser.add_argument("--publish",type=Path,help="Optional aggregate-only JSON path in a dedicated directory")
    args=parser.parse_args()
    if not 1<=args.slots<=8640:
        parser.error("Provide 1 to 8640 ten-second slots")
    if args.publish and args.publish.suffix != ".json":
        parser.error("Publish path must end in .json")
    run(args.root,args.slots,args.publish)
