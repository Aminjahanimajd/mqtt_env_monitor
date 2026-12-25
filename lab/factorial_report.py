"""Audit physical six-arm experiments and generate shareable, ID-free evidence."""
import argparse
from collections import Counter
from itertools import product
import json
from pathlib import Path
import random
from statistics import median

from lab.campaign import POLICIES
from lab.compare import readonly, require
from lab.soak import clock_bounds
from lab.study_report import load, write_csv

LABELS = dict(fifo="FIFO", priority="Priority", reserve="Reserve only",
              both="Priority + reserve", edf="Earliest deadline", wrr="Weighted round robin")
DEADLINES = (100, 500, 1000, 1500, 2000, 3000, 5000, 8000)
CONTRASTS = ("both-priority","priority-fifo","reserve-fifo","interaction","both-edf","both-wrr")


def extra(events):
    widths, service = [], []
    missing = 0
    attempts = Counter()
    ack = {}
    alarms = set()
    for e in events:
        n = e.get("n")
        if e["event"] == "sample" and e["alarm"]:
            alarms.add(n)
        if e["event"] == "dispatch":
            attempts[n] += 1
            require(attempts[n] == e["attempt"],"attempt mismatch")
        if e["event"] != "ack":
            continue
        require(n in attempts and 0 <= e["at"] <= e["t"], "bad acknowledgement")
        delay = 1000*(e["at"]-n*.25)
        ack.setdefault(n,delay)
        stamp = e.get("clock_ns")
        if stamp is None:
            missing += 1
            continue
        t1,t2,t3,t4 = stamp["stamps"]
        require(stamp==clock_bounds(t1,[t2,t3],t4),"clock mismatch")
        widths.append((stamp["upper"]-stamp["lower"])/1e6)
        service.append((t3-t2)/1e6)
    return dict(ordinary_acked=len(ack.keys()-alarms),clock_windows=len(widths),
                clock_missing=missing,median_width_ms=round(median(widths),4) if widths else None,
                median_storage_path_ms=round(median(service),4) if service else None,
                **{f"alarm_{d}ms":sum(ack.get(n,float("inf"))<=d for n in alarms)
                   for d in DEADLINES})


def collect(root, smoke=False, seed=8100):
    rows = load(root,smoke=smoke,factorial=True,seed=seed)
    sender = root/"sender"
    require({p.stem for p in sender.glob("*.db")}=={r["run"] for r in rows},"outbox count")
    for row in rows:
        rid = row.pop("run")
        row.pop("epoch")
        db = readonly(sender/(rid+".db"))
        try:
            require(db.execute("PRAGMA integrity_check").fetchone()==("ok",),"damaged outbox")
        finally:
            db.close()
        events = list(map(json.loads,(sender/(rid+".jsonl")).read_text().splitlines()))
        row.update(extra(events))
        require(row["alarm_timely"]==row["alarm_2000ms"],"deadline mismatch")
        require(row["acked"]<=row["received"]<=row["attempts"],"inconsistent counts")
    return rows


def contrasts(values):
    a,b,c,d,e,f = [values[p] for p in POLICIES]
    return (d-b,b-a,c-a,d-b-c+a,d-e,d-f)


def confidence(diffs):
    # Unit of replication is one six-arm block, never an individual alarm.
    rng = random.Random(8100)
    size = len(diffs)
    boot = sorted(sum(rng.choices(diffs,k=size)) for _ in range(10000))
    scale = 100/(15*size)
    extreme = sum(abs(sum(s*d for s,d in zip(signs,diffs)))>=abs(sum(diffs))
                  for signs in product((-1,1),repeat=size))
    return dict(effect_pp=round(scale*sum(diffs),3),low_pp=round(scale*boot[249],3),
                high_pp=round(scale*boot[9749],3),p=extreme/(2**size),
                wins=sum(d>0 for d in diffs),ties=diffs.count(0),losses=sum(d<0 for d in diffs))


def compare(rows):
    by_block = {}
    for r in rows:
        group = by_block.setdefault(r["repeat"],{})
        require(r["policy"] not in group,"duplicate arm")
        group[r["policy"]] = r
    require(set(by_block)==set(range(1,13)) and all(set(b)==set(POLICIES)
            for b in by_block.values()),"missing blocks")
    paired = []
    for block,group in sorted(by_block.items()):
        for i,name in enumerate(CONTRASTS):
            paired.append(dict(block=block,contrast=name,**{
                k:contrasts({p:r[k] for p,r in group.items()})[i]
                for k in ("alarm_timely","routine_timely","ordinary_acked","timeouts","received")}))
    effects = [dict(contrast=name,**confidence([d["alarm_timely"] for d in paired
                                                if d["contrast"]==name])) for name in CONTRASTS]
    prev = 0
    for i,r in enumerate(sorted(effects,key=lambda x:x["p"])):
        prev = r["holm"] = min(1,max(prev,(len(effects)-i)*r["p"]))
    return paired,effects


def aggregate(rows):
    totals = []
    for policy in POLICIES:
        arm = [r for r in rows if r["policy"]==policy]
        keys = ("generated","alarms","alarm_timely","routine_timely","ordinary_acked",
                "attempts","acked","received","pending","duplicates","timeouts","errors",
                "clock_windows","clock_missing","sender_throttle_samples","receiver_throttle_samples")
        totals.append(dict(policy=policy, **{k:sum(r[k] for r in arm) for k in keys},
                           **{f"alarm_{d}ms":sum(r[f"alarm_{d}ms"] for r in arm) for d in DEADLINES}))
    return totals


def build(root, dest, seed=8100):
    rows = collect(root,seed=seed)
    paired,effects = compare(rows)
    totals = aggregate(rows)
    dest.mkdir(parents=True,exist_ok=False)
    for name,table in (("trials",rows),("paired",paired),("effects",effects),("summary",totals)):
        write_csv(dest/(name+".csv"),table)
    template = Path(__file__).with_name("factorial.html").read_text(encoding="utf-8-sig")
    data = json.dumps(dict(rows=totals,labels=LABELS,effect=effects[0]),allow_nan=False)
    (dest/"factorial.html").write_text(template.replace("/*DATA*/",data),encoding="utf-8")
    print(json.dumps(totals,indent=2))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("dest",type=Path)
    parser.add_argument("--seed",type=int,default=8100)
    args = parser.parse_args()
    build(args.root,args.dest,args.seed)
