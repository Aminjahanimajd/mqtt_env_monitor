"""Reproduce, independently recount, and seal local evidence."""
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import statistics
import subprocess
import sys
import zipfile


def require(condition, label):
    if not condition:
        raise ValueError(label)


def recount(root):
    plan = json.loads((root/"plan.json").read_text())
    with (root/"trials.csv").open() as file:
        rows = list(csv.DictReader(file))
    import itertools
    keys = ("seeds","rates","supply","outage","network","policies")
    expected = set(itertools.product(*[list(map(str,plan[k])) for k in keys]))
    results = {}
    with gzip.open(root/"events.jsonl.gz","rt") as log:
        for i,(r,line) in enumerate(zip(rows,log,strict=True)):
            trial,jobs,events = json.loads(line)
            require(trial==i==int(r["trial"]), "trial mismatch")
            expected.remove(tuple(r[k] for k in ("seed","rate","supply","outage","network","policy")))
            alarms = {n for n,(_,alarm) in enumerate(jobs) if alarm}
            stored,acked = set(),{}
            for n,t,arrival,ack in events:
                require(0<=n<len(jobs) and jobs[n][0]<=t<24000 and n not in acked,"dispatch")
                if arrival is not None and arrival<=24000:
                    stored.add(n)
                if ack is not None and ack<=24000:
                    require(n in stored and t<=arrival<=ack,"receipt")
                    acked[n] = ack-jobs[n][0]
            counters = dict(ordinary=len(jobs)-len(alarms),alarms=len(alarms),attempts=len(events),
                            stored=len(stored),confirmed=len(acked),ordinary_ok=len(acked.keys()-alarms),
                            timeouts=sum(ack is None and t<=23200 for n,t,a,ack in events))
            counters.update({f"d{d}":sum(n in alarms and lag<=d for n,lag in acked.items())
                             for d in plan["deadlines"]})
            require(all(int(r[k])==v for k,v in counters.items()),"counter disagreement")
            results.setdefault(r["policy"],[]).append((counters["d2000"]/len(alarms),
                                                        counters["ordinary_ok"]/counters["ordinary"]))
    require(not expected, "missing arms")
    means = {k:[statistics.mean(col) for col in zip(*v)] for k,v in results.items()}
    contrast = json.loads((root/"effects.json").read_text())["both-priority"]["pp"]
    require(abs(100*(means["both"][0]-means["priority"][0])-contrast)<1e-8,"effect")
    return means


def mqtt(root):
    records = {}
    require(not (root/"receiver.db-wal").exists(),"Close receiver and checkpoint WAL first")
    db = sqlite3.connect((root/"receiver.db").resolve().as_uri()+"?mode=ro&immutable=1",uri=True)
    try:
        require(db.execute("PRAGMA integrity_check").fetchone()==("ok",),"database")
        for path in root.glob("*.jsonl"):
            events = list(map(json.loads,path.read_text().splitlines()))
            start = events[0]
            samples = {e["n"]:e for e in events if e["event"]=="sample"}
            acks = {e["n"]:e["at"] for e in events if e["event"]=="ack"}
            stored = {r[0] for r in db.execute("SELECT n FROM receipts WHERE run=?",(path.stem,))}
            require(start["run"]==path.stem and events[-1]["event"]=="end" and
                    set(samples)==set(range(80)) and acks.keys()<=stored<=samples.keys()
                    and len(acks)+events[-1]["pending"]==80,"MQTT conservation")
            drift = events[-1]["epoch"]-start["epoch"]-events[-1]["t"]
            records[start["policy"]] = dict(stored=len(stored),ack=len(acks),
                wall_minus_monotonic_s=drift, clock_warning=abs(drift)>.05,
                timely=sum(samples[n]["alarm"] and t-samples[n]["scheduled"]<=2 for n,t in acks.items()),
                ordinary=sum(not samples[n]["alarm"] for n in acks),
                timeout=sum(e["event"]=="timeout" for e in events))
    finally:
        db.close()
    require(len(records)==6,"missing policy")
    return records


def observer(folder):
    gate = {int(s):float(t) for t,m,s in map(str.split,(folder/"gate.txt").read_text().splitlines())
            if m=="unknown"}
    report = {}
    for name in "ab":
        data = json.loads((folder/(name+".json")).read_text())
        require([i for i,*_ in data]==list(range(len(data))),"slots")
        for state in ("fresh","stale"):
            group = [(s,t) for i,t,f,s in data if state==f]
            report[name+"_"+state] = [len(group),sum(s in gate and 0<=t-gate[s]<15 for s,t in group)]
    return report


def summarize(root):
    cost = json.loads((root/"cost.json").read_text())
    pairs = {(r["block"],r["enabled"]):r for r in cost}
    require(len(cost)==len(pairs)==24,"pairs")
    delta = {k.removesuffix("_ns"):statistics.median((pairs[b,True][k]-pairs[b,False][k])/1e6 for b in range(12))
             for k in ("wall_ns","cpu_ns")}
    checks = json.loads((root/"netem.json").read_text())
    require(len(checks)==144,"echo")
    return dict(simulated=recount(root),mqtt=mqtt(root/"mqtt"),cost_delta_ms=delta,
                invalid_clock=sum(not r["clock_valid"] for r in checks),
                recovery=len(json.loads((root/"crash.json").read_text())))


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def manifest(root):
    return {p.relative_to(root).as_posix():sha(p) for p in sorted(root.rglob("*"))
            if p.is_file() and p!=root/"manifest.json"}


def seal(root):
    content = json.dumps(manifest(root),indent=2)
    with (root/"manifest.json").open("x") as stream:
        stream.write(content)
    archive = root.parent/(sha(root/"manifest.json")+".zip")
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED) as z:
        for p in root.rglob("*"):
            if p.is_file():
                z.write(p,p.relative_to(root))
    with zipfile.ZipFile(archive) as z:
        require(z.testzip() is None,"archive CRC")
        for name,value in json.loads(content).items():
            require(hashlib.sha256(z.read(name)).hexdigest()==value,"archive hash")
    archive.chmod(0o444)
    print(archive,sha(archive))


def verify(root):
    require(manifest(root)==json.loads((root/"manifest.json").read_text()),"manifest mismatch")
    require(summarize(root)==json.loads((root/"summary.json").read_text()),"summary mismatch")


def finish(root):
    (root/"summary.json").write_text(json.dumps(summarize(root),indent=2))
    (root/"versions.txt").write_text(platform.platform()+"\n"+sys.version+"\n"+
        subprocess.check_output([sys.executable,"-m","pip","freeze"],text=True))
    (root/"source").mkdir()
    for name in ("campaign","field_checks","matched_mqtt","rig_forecast","resilience","reproduce"):
        shutil.copyfile(Path(__file__).with_name(name+".py"),root/"source"/(name+".py"))
    seal(root)
    verify(root)


if __name__=="__main__":
    root = Path(sys.argv[2])
    if sys.argv[1]=="verify":
        verify(root)
    elif sys.argv[1]=="run":
        os.environ["OMP_NUM_THREADS"]="1"
        from lab import campaign, matched_mqtt, rig_forecast
        campaign.campaign(root)
        rig_forecast.forecast(root,root.parent/"hydraulics.zip")
        subprocess.run([sys.executable,"-m","lab.field_checks",str(root)],check=True)
        matched_mqtt.launch(root/"mqtt")
        finish(root)
    else:
        raise SystemExit("Use run NEW_DIRECTORY or verify EXISTING_DIRECTORY")

