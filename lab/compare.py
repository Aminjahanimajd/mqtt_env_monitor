"""Audit the two boards' independent records. Run after clean process exit."""
import argparse
from collections import Counter
import csv
import json
from math import ceil
from pathlib import Path
import sqlite3
from statistics import median

from lab.resilience import digest, trace, N, END, PERIOD, POLICIES


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def resource_summary(samples, start, end):
    rows = [r for r in samples if start <= float(r["epoch"]) <= end]
    require(len(rows) >= 2, "insufficient resource samples")
    seconds = float(rows[-1]["mono"]) - float(rows[0]["mono"])
    cpu = float(rows[-1]["cpu_s"]) - float(rows[0]["cpu_s"])
    return dict(cpu_pct=round(100*cpu/seconds, 3),
                peak_rss_mib=round(max(int(r["rss_kib"]) for r in rows)/1024, 2),
                peak_temp_c=round(max(int(r["temp_mc"]) for r in rows)/1000, 2),
                min_mhz=min(int(r["clock_khz"]) for r in rows)/1000,
                throttle_samples=sum(r["throttle"] != "throttled=0x0" for r in rows),
                samples=len(rows))


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1", uri=True)


def audit(path, receiver, resources):
    events = [json.loads(line) for line in path.read_text().splitlines()]
    meta, end = events[0], events[-1]
    rid = path.stem
    require(meta["event"] == "start" and meta["run"] == rid and end["event"] == "end", "invalid run")
    require(meta["trace"] == digest([trace(n) for n in range(N)]), "trace mismatch")
    def select(event):
        return [r for r in events if r["event"] == event]
    samples = select("sample")
    require([r["n"] for r in samples] == list(range(N)), "sample gap")
    require(all(r["alarm"] == trace(r["n"])["alarm"] and r["scheduled"] == r["n"]*PERIOD
                for r in samples), "sample label or schedule")
    sends = select("dispatch")
    require(len(sends) == end["used"] and end["left"] >= 0 and
            meta["capacity"]+end["generated"] == end["used"]+end["overflow"]+end["left"], "budget mismatch")
    require(all(s["left"] >= 0 and not (5 <= s["t"] < 11 or 14 <= s["t"] < 15)
                for s in sends), "dispatch in blocked interval")
    require(len(select("disconnect")) == len(select("restore")) == 1, "intervention count")
    rows = receiver.execute("SELECT n,digest,body,copies FROM receipts WHERE run=?",(rid,)).fetchall()
    delivered = {n for n,_,_,_ in rows}
    require(delivered <= {r["n"] for r in sends}, "unexplained delivery")
    require(all(h == digest(trace(n)) == digest(json.loads(body)) for n,h,body,_ in rows), "receipt digest")
    ack = {}
    for row in select("ack"):
        ack.setdefault(row["n"],row["at"])
    require(ack.keys() <= delivered, "unverified ack")
    db = readonly(path.with_suffix(".db"))
    pending = {n for n, in db.execute("SELECT n FROM pending")}
    db.close()
    require(len(pending) == end["pending"], "queue size mismatch")
    if meta["policy"] != "direct":
        require(pending == set(range(N))-ack.keys(), "unaccounted buffered samples")
    delays = {n:t-n*PERIOD for n,t in ack.items()}
    require(all(t >= 0 for t in delays.values()), "negative delay")
    alarms = {n for n in range(N) if trace(n)["alarm"]}
    timely = {n for n,v in delays.items() if v <= 2}
    restored = select("restore")[0]["t"]
    recovered = [t-restored for n,t in ack.items() if n*PERIOD >= restored and t >= restored]
    result = dict(run=rid,profile=meta["profile"],policy=meta["policy"],repeat=meta["repeat"],
                  generated=N,received=len(rows),acked=len(ack),pending=len(pending),
                  skipped=len(select("skipped")),duplicates=sum(k-1 for *_,k in rows),
                  attempts=len(sends),timeouts=len(select("timeout")),errors=sum(s["rc"]!=0 for s in sends),
                  alarms=len(alarms),alarm_delivered=len(alarms & delivered),
                  alarm_timely=len(alarms & timely),routine_timely=len(timely-alarms),
                  p95_ack_ms=round(sorted(delays.values())[ceil(.95*len(delays))-1]*1000,1) if delays else None,
                  recovery_ms=round(min(recovered)*1000,1) if recovered else None,
                  queue_peak=max(r["depth"] for r in samples),
                  db_bytes=path.with_suffix(".db").stat().st_size,
                  max_tick_lag_ms=round(1000*max(s["t"]-s["scheduled"] for s in samples),2),
                  disconnect_s=round(select("disconnect")[0]["t"],4),restore_s=round(restored,4),
                  credits_produced=end["generated"],credits_used=end["used"],credits_left=end["left"])
    for label, series in resources.items():
        data = resource_summary(series,meta["epoch"],end["epoch"])
        result.update({label+"_"+k:v for k,v in data.items()})
    return result


def compare(root, repeats=3):
    resources = {}
    for label in ("sender","receiver"):
        with (root/label/"resources.csv").open(newline="") as file:
            resources[label] = list(csv.DictReader(file))
    db = readonly(root/"receiver/receiver.db")
    rows = [audit(p,db,resources) for p in sorted((root/"sender").glob("*.jsonl"))]
    require({r[0] for r in db.execute("SELECT DISTINCT run FROM receipts")} <=
            {r["run"] for r in rows}, "unaccounted receiver trial")
    db.close()
    expected = Counter((s,p,i) for s in ("ample","scarce") for p in POLICIES for i in range(1,repeats+1))
    require(Counter((r["profile"],r["policy"],r["repeat"]) for r in rows)==expected, "incomplete design")
    with (root/"trials.csv").open("w",newline="") as file:
        writer = csv.DictWriter(file,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(sorted(rows,key=lambda r:(r["profile"],r["policy"],r["repeat"])))
    for s in ("ample","scarce"):
        for p in POLICIES:
            group = [r for r in rows if r["profile"]==s and r["policy"]==p]
            print(s,p,*(f"{key}={sum(r[key] for r in group)}" for key in
                        ("received","alarm_timely","routine_timely","pending","duplicates","timeouts")),
                  "median sender CPU",median(r["sender_cpu_pct"] for r in group))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--repeat",type=int,default=3)
    args = parser.parse_args()
    compare(args.root,args.repeat)
