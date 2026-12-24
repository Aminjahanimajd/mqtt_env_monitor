"""Two-node fault experiment. No key material. Run separately from the workbench."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from queue import Empty, Queue
import shutil
import signal
import sqlite3
import subprocess
from threading import Event, Thread
from time import monotonic, process_time, sleep, time, time_ns
from uuid import uuid4, UUID

import paho.mqtt.client as mqtt

TOPIC = "phoqus/bench/v1/"
POLICIES = ("direct", "fifo", "adaptive")
N = 80
PERIOD = .25
END = 24
LIMIT = 256


def pump(n):
    hot = 38 <= n <= 49 or 62 <= n <= 66
    return dict(n=n, vibration=round((8 if hot else 2) + (n % 5) / 10, 1),
                celsius=(79 if hot else 54) + n % 3)


def trace(n):
    """Illustrative pump bearing trace. Thresholds belong only to this fixture."""
    data = pump(n)
    data["alarm"] = n > 0 and all(r["vibration"] >= 8 and r["celsius"] >= 79
                                   for r in (pump(n-1), data))
    return data


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


class Budget:
    """Simulated integer credits. One credit per dispatch including any retry."""
    def __init__(self, profile):
        self.cap = 5 if profile == "scarce" else 100
        self.left = self.cap
        self.generated = self.used = self.overflow = self.step = 0

    def advance(self, now):
        while self.step < int(now / PERIOD):
            self.step += 1
            if not 5 <= self.step * PERIOD < 11:
                self.generated += 1
                if self.left < self.cap:
                    self.left += 1
                else:
                    self.overflow += 1

    def allow(self, now, urgent, policy):
        if 14 <= now < 15:  # simulated status API unreachable
            return False
        reserve = 2 if policy == "adaptive" and not urgent and now < 20 else 0
        return self.left > reserve


def database(path):
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    return db


def outbox(db):
    db.execute("""CREATE TABLE IF NOT EXISTS pending(
        n INTEGER PRIMARY KEY, alarm INTEGER, body TEXT, tries INTEGER DEFAULT 0)""")


def enqueue(db, data):
    if db.execute("SELECT COUNT(*) FROM pending").fetchone()[0] >= LIMIT:
        return False
    with db:
        db.execute("INSERT INTO pending(n,alarm,body) VALUES(?,?,?)",
                   (data["n"], data["alarm"], json.dumps(data)))
    return True


def head(db, policy):
    order = "alarm DESC,n" if policy in ("adaptive", "priority") else "n"
    return db.execute("SELECT n,alarm,body,tries FROM pending ORDER BY "+order+" LIMIT 1").fetchone()


def receipt(db, packet):
    rid, data = packet["run"], packet["sample"]
    if str(UUID(rid)) != rid or type(data["n"]) is not int or not 0 <= data["n"] < N:
        raise ValueError("Invalid trial ID or sequence")
    checksum = digest(data)
    if checksum != digest(trace(data["n"])):
        raise ValueError("Unexpected synthetic payload")
    with db:
        db.execute("""INSERT INTO receipts VALUES(?,?,?,?,?,1)
                   ON CONFLICT(run,n) DO UPDATE SET copies=copies+1""",
                   (rid, data["n"], checksum, time(), json.dumps(data)))
    return {"run":rid, "n":data["n"], "digest":checksum}


def resources(root, stop):
    """Separate process RSS from host-wide counters. No device addresses."""
    import resource
    def read(path):
        try:
            return Path(path).read_text().strip()
        except OSError:
            return ""
    def throttle():
        try:
            return subprocess.check_output(["vcgencmd","get_throttled"], timeout=1,
                                           stderr=subprocess.DEVNULL).decode().strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    with (root/"resources.csv").open("x", newline="") as f:
        writer = csv.writer(f)
        writer.writerow("epoch,mono,cpu_s,rss_kib,hwm_kib,available_kib,temp_mc,clock_khz,throttle,free_bytes,db_bytes,rx_bytes,tx_bytes".split(","))
        while not stop.is_set():
            mem = dict((line.split(":")[0],line.split()[1]) for line in
                       (read("/proc/self/status")+"\n"+read("/proc/meminfo")).splitlines()
                       if line.startswith(("VmRSS:", "MemAvailable:")))
            writer.writerow([time(),monotonic(),process_time(),mem.get("VmRSS"),
                             resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,mem.get("MemAvailable"),
                             read("/sys/class/thermal/thermal_zone0/temp"),
                             read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq"),
                             throttle(),shutil.disk_usage(root).free,
                             sum(p.stat().st_size for p in root.glob("*.db*") if p.exists()),
                             *[read("/sys/class/net/wlan0/statistics/"+s+"_bytes") for s in ("rx","tx")]])
            f.flush()
            stop.wait(1)


def connect(topic, handler, ready):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    def connected(c, userdata, flags, reason, properties):
        if not reason.is_failure:
            c.subscribe(topic, qos=1)
    def subscribed(c, userdata, mid, codes, properties):
        if codes and not codes[0].is_failure:
            ready.set()
    client.on_connect = connected
    client.on_subscribe = subscribed
    client.on_disconnect = lambda *_: ready.clear()
    client.on_message = handler
    client.connect_async("127.0.0.1",28883,keepalive=15)
    client.loop_start()
    return client


def close(client):
    if client:
        client.disconnect()
        client.loop_stop()


def receive(root, stop, topic=TOPIC, started=None):
    ready = Event()
    # The MQTT loop is the only writer. Acknowledge only after SQLite commit.
    db = sqlite3.connect(root/"receiver.db", check_same_thread=False)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("""CREATE TABLE IF NOT EXISTS receipts(run TEXT,n INTEGER,digest TEXT,epoch REAL,body TEXT,
               copies INTEGER,PRIMARY KEY(run,n))""")
    def store(c, userdata, msg):
        arrived = time_ns()
        if len(msg.payload) > 1024:
            return
        try:
            packet = json.loads(msg.payload)
            ack = receipt(db, packet)
            if type(packet.get("sent_ns")) is int:
                ack["clock"] = [packet["sent_ns"],arrived,time_ns()]
        except (TypeError, ValueError, KeyError, AttributeError):
            return
        c.publish(topic+"ack/"+ack["run"], json.dumps(ack), qos=1)
    client = connect(topic+"data", store, ready)
    try:
        if not ready.wait(10):
            raise RuntimeError("Broker unavailable")
        if started is not None:
            started.set()
        print("Receiver ready",flush=True)
        stop.wait()
    finally:
        close(client)
        db.close()


def trial(root, policy, profile, repeat, topic=TOPIC, selector=None, timing=False):
    streak = 0
    jobs = [(round(i*PERIOD*1000),trace(i)["alarm"]) for i in range(N)]
    rid = str(uuid4())
    print(rid, policy, profile, repeat, flush=True)
    ready = Event()
    acks = Queue(maxsize=256)
    def handle(client, userdata, msg):
        received = time_ns()
        try:
            ack = json.loads(msg.payload)
            if ack["run"] == rid and type(ack["n"]) is int and 0 <= ack["n"] < N and not acks.full():
                acks.put_nowait((ack["n"],ack["digest"],monotonic(),ack.get("clock"),received))
        except (ValueError, KeyError, TypeError):
            return
    def open_link():
        return connect(topic+"ack/"+rid, handle, ready)
    db = database(root/(rid+".db"))
    outbox(db)
    budget = Budget(profile)
    client = open_link()
    try:
        if not ready.wait(10):
            raise RuntimeError("No MQTT subscription")
        with (root/(rid+".jsonl")).open("x", buffering=1) as log:
            start = monotonic()
            def record(event, **args):
                print(json.dumps(dict(event=event,t=monotonic()-start,**args)),file=log)
            record("start",run=rid,policy=policy,profile=profile,repeat=repeat,epoch=time(),
                   topic=topic, trace=digest([trace(i) for i in range(N)]),capacity=budget.cap)
            tick = 0
            down = restored = False
            inflight = None
            previous = None
            while (now := monotonic()-start) < END:
                if now >= 5 and not down:
                    down = True
                    record("disconnect")
                    close(client)
                    client = None
                    ready.clear()
                if now >= 11 and not restored:
                    restored = True
                    record("restore")
                    client = open_link()
                budget.advance(now)
                status = (ready.is_set(), not 14 <= now < 15)
                if status != previous:
                    record("state",online=status[0],known=status[1])
                    previous = status
                while True:
                    try:
                        seq, checksum, at, stamps, received = acks.get_nowait()
                    except Empty:
                        break
                    if checksum != digest(trace(seq)):
                        continue
                    with db:
                        db.execute("DELETE FROM pending WHERE n=? AND tries>0",(seq,))
                    if inflight and seq == inflight[0]:
                        inflight = None
                    details = {}
                    if timing:
                        from lab.soak import clock_bounds
                        details["clock_ns"] = None
                        if isinstance(stamps,list) and len(stamps)==3 and type(stamps[0]) is int:
                            details["clock_ns"] = clock_bounds(stamps[0],stamps[1:],received)
                    record("ack",n=seq,at=at-start,**details)
                if inflight and now-inflight[1] > .8:
                    record("timeout",n=inflight[0])
                    inflight = None
                direct = None
                if tick < N and now >= tick*PERIOD:
                    data = trace(tick)
                    record("sample",n=tick,alarm=data["alarm"],scheduled=tick*PERIOD,
                           left=budget.left,generated=budget.generated,used=budget.used,
                           overflow=budget.overflow,depth=db.execute("SELECT count(*) FROM pending").fetchone()[0])
                    if policy == "direct":
                        direct = (tick,data["alarm"],json.dumps(data),0)
                    elif not enqueue(db,data):
                        record("overflow",n=tick)
                    tick += 1
                if selector is not None and not inflight:
                    queue = {r[0]:r for r in db.execute(
                        "SELECT n,alarm,body,tries FROM pending ORDER BY n")}
                    selected = selector(queue,jobs,policy,budget.left,int(now*1000),streak)
                    row = queue.get(selected)
                else:
                    row = direct if policy == "direct" else (head(db,policy) if not inflight else None)
                if row and client and ready.is_set() and budget.allow(now,row[1],policy):
                    seq,urgent,body,tries = row
                    streak = streak+1 if urgent else 0
                    if policy != "direct":
                        with db:
                            db.execute("UPDATE pending SET tries=tries+1 WHERE n=?",(seq,))
                        inflight = (seq,now)
                    payload = dict(run=rid,sample=json.loads(body))
                    if timing:
                        payload["sent_ns"] = time_ns()
                    packet = json.dumps(payload)
                    info = client.publish(topic+"data",packet,qos=1)
                    budget.used += 1
                    budget.left -= 1
                    record("dispatch",n=seq,attempt=tries+1,rc=int(info.rc),left=budget.left)
                elif direct:
                    record("skipped",n=direct[0])
                sleep(.01)
            record("end",epoch=time(),generated=budget.generated,used=budget.used,left=budget.left,
                   overflow=budget.overflow,pending=db.execute("SELECT count(*) FROM pending").fetchone()[0])
    finally:
        close(client)
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role",choices=("receive","send"))
    parser.add_argument("root",type=Path)
    parser.add_argument("--repeat",type=int,choices=range(1,11),default=3)
    args = parser.parse_args()
    args.root.mkdir()
    stop = Event()
    monitor = Thread(target=resources,args=(args.root,stop),daemon=True)
    monitor.start()
    try:
        if args.role == "receive":
            signal.signal(signal.SIGTERM,lambda *_:stop.set())
            receive(args.root,stop)
        else:
            for i in range(args.repeat):
                profiles = ("ample","scarce") if i%2 == 0 else ("scarce","ample")
                for profile in profiles:
                    offset = i%3
                    for policy in POLICIES[offset:]+POLICIES[:offset]:
                        trial(args.root,policy,profile,i+1)
    finally:
        stop.set()
        monitor.join(3)


if __name__ == "__main__":
    main()
