"""Generate and independently recount a minimal, address-free evidence extract."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import csv
import json
from pathlib import Path
import sqlite3

POLICIES = ("fifo", "priority", "adaptive")


def check(ok, label):
    if not ok:
        raise ValueError(label)


def extract(root, target):
    # Require the paired raw audit before extracting sample data.
    from lab.study_report import load, write_csv
    trials = load(root)
    target.mkdir()
    compact, samples = [], []
    with closing(sqlite3.connect((root/"receiver/receiver.db").resolve().as_uri()+
                                 "?mode=ro&immutable=1",uri=True)) as db:
        for index,row in enumerate(trials):
            compact.append({"order":index+1,**{k:v for k,v in row.items()
                                               if k not in ("run","epoch","db_bytes")}})
            records = (root/"sender"/(row["run"]+".jsonl")).read_text().splitlines()
            events = [json.loads(e) for e in records]
            attempts = Counter(e["n"] for e in events if e["event"]=="dispatch")
            acks = {}
            for e in events:
                if e["event"]=="ack":
                    acks.setdefault(e["n"],e["at"])
            copies = dict(db.execute("SELECT n,copies FROM receipts WHERE run=?",(row["run"],)))
            for n in range(80):
                samples.append(dict(repeat=row["repeat"],policy=row["policy"],n=n,
                                    dispatches=attempts[n],copies=copies.get(n,0),ack_s=acks.get(n)))
    write_csv(target/"trials.csv",compact)
    write_csv(target/"samples.csv",samples)
    verify(target)


def verify(target):
    def read(name):
        with (target/name).open(newline="") as src:
            return list(csv.DictReader(src))
    def key(r):
        return int(r["repeat"]),r["policy"]
    trials = read("trials.csv")
    samples = defaultdict(list)
    for r in read("samples.csv"):
        samples[key(r)].append(r)
    design = {(i,p) for i in range(1,13) for p in POLICIES}
    check(len(trials)==36 and set(map(key,trials))==set(samples)==design, "trial matrix")
    orders = Counter()
    for block in range(1,13):
        group = trials[(block-1)*3:block*3]
        check(all(int(t["repeat"])==block for t in group),"block order")
        orders[tuple(t["policy"] for t in group)]+=1
    check(len(orders)==6 and set(orders.values())=={2},"unbalanced orders")
    totals=defaultdict(Counter)
    for t in trials:
        rows=samples[key(t)]
        check(sorted(int(r["n"]) for r in rows)==list(range(80)), "sequence coverage")
        counts=Counter()
        for r in rows:
            n=int(r["n"])
            alarm=39<=n<=49 or 63<=n<=66
            copies=int(r["copies"])
            sent=int(r["dispatches"])
            check(copies>=0 and sent>=0 and (not copies or sent), "impossible receipt")
            counts["attempts"]+=sent
            counts["received"]+=int(copies>0)
            counts["duplicates"]+=max(0,copies-1)
            counts["alarm_delivered"]+=int(copies>0 and alarm)
            counts["alarms"]+=int(alarm)
            if r["ack_s"]:
                at=float(r["ack_s"])
                check(copies>0 and n/4<=at<=24,"invalid acknowledgement")
                counts["acked"]+=1
                if at-n/4<=2:
                    counts["alarm_timely" if alarm else "routine_timely"]+=1
            else:
                counts["pending"]+=1
        for k in ("attempts","received","duplicates","alarm_delivered","alarms","acked",
                  "alarm_timely","routine_timely","pending"):
            check(int(t[k])==counts[k],f"{key(t)} {k}")
        totals[t["policy"]].update(counts)
    for p in POLICIES:
        print(p,dict(totals[p]))
    return totals


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target",type=Path)
    parser.add_argument("--from-archive",type=Path)
    args=parser.parse_args()
    if args.from_archive:
        extract(args.from_archive,args.target)
    else:
        verify(args.target)
