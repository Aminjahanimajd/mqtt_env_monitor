"""Read-only forensic cross-checks for the December lab archives. No device access."""
import argparse
import csv
import hashlib
import json
import sqlite3
import tarfile
import tempfile
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path
from statistics import median


from lab.analyze import inspect_run
from lab.compare import audit, readonly, require
from lab.maintenance import evaluate, scores
from lab.study_report import load
from lab.study_extract import extract
from lab.recorder_checks import paired


def table(path):
    with path.open(newline="") as src:
        return list(csv.DictReader(src))


def records(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def check_archives(data):
    counts = {}
    for f,base,prefix in [
            ("AI-PHOQUS-physical-20261223.zip","physical-20261223",""),
            ("AI-PHOQUS-resilience.zip","resilience","data/"),
            ("study8/verified-study.zip","study8","")]:
        with zipfile.ZipFile(data/f) as z:
            require(z.testzip() is None and len(z.namelist()) == len(set(z.namelist())), f)
            if "SHA256SUMS" in z.namelist():
                for line in z.read("SHA256SUMS").decode().splitlines():
                    digest,name=line.split(None,1)
                    require(hashlib.sha256(z.read(name)).hexdigest()==digest,name)
            n=0
            for name in z.namelist():
                if not name.startswith(prefix) or name.startswith(("docs/","lab/")):
                    continue
                require(z.read(name)==(data/base/name.removeprefix(prefix)).read_bytes(),name)
                n+=1
            counts[f]=n
    return counts


def monitor(d):
    rows = table(d/"runs.csv")
    require(Counter((r["case"],int(r["repeat"])) for r in rows)==Counter(
        (c,i) for c in ("telemetry","reserve","normal","link","service") for i in range(1,4)), "matrix design")
    checks=table(d/"verification.csv")
    require(len(checks)==30 and len({(r["run_id"],r["format"]) for r in checks})==30,"export coverage")
    for r in checks:
        file=d/r["run_id"]/("report."+r["format"])
        require(hashlib.sha256(file.read_bytes()).hexdigest()==r["archived"]==r["downloaded"],"export")
    totals=Counter()
    for r in rows:
        folder=d/r["id"]
        result=inspect_run(folder)
        require(result["check"]=="ok" and all(str(v if v is not None else "")==r[k]
                for k,v in result.items()),"matrix recount "+str(result))
        generated={e["sequence"]:20+e["tick"]%10/10 for e in records(folder/"sender.jsonl")
                   if e["event"]=="accepted"}
        evidence=json.loads((folder/"report.json").read_text())["evidence"]
        require({e["sequence"]:e["temperature_c"] for e in evidence if e["kind"]=="mqtt"}==generated,
                "temperature mismatch")
        for e in evidence:
            if e["kind"]!="probe":
                continue
            middle=16<=e["scheduled_s"]<32
            expected={"service":(503,None),"reserve":(200,4)}.get(r["case"],(200,42)) if middle else (200,42)
            require((e["http_status"],e["stored_keys"])==expected,"incorrect status")
        totals.update({k:result[k] for k in ("planned","accepted","matched","skipped","probes","read_503","status_503","low","buffered")})
    return totals


def read_receipts(db):
    require(db.execute("pragma integrity_check").fetchall()==[("ok",)],"integrity")
    return {(r,n):(h,copies) for r,n,h,copies in db.execute("select run,n,digest,copies from receipts")}


def old_recovery(root):
    with tempfile.TemporaryDirectory() as work:
        with tarfile.open(root/"rawB.tgz") as src:
            for name in ("receiver.db","receiver.db-wal","resources.csv"):
                body=src.extractfile("bench1/"+name).read()
                (Path(work)/name).write_bytes(body)
        with closing(sqlite3.connect(Path(work)/"receiver.db")) as db:
            orig=read_receipts(db)
        raw=(Path(work)/"resources.csv").read_bytes()
        cleaned=(root/"receiver/resources.csv").read_bytes()
        require(raw.rstrip(b"\x00")==cleaned, "nontrivial sensor edits")
        with closing(readonly(root/"receiver/receiver.db")) as db:
            require(orig==read_receipts(db),"WAL snapshot mismatch")
    with tarfile.open(root/"rawA.tgz") as tar:
        for path in (root/"sender").glob("*"):
            if path.suffix in (".db",".jsonl",".csv"):
                source = tar.extractfile("bench1/"+path.name).read()
                local = path.read_bytes()
                if path.suffix==".db":
                    # SQLite backup may update the file change counter and writer version.
                    require(len(local)==len(source) and all(i in (27,95,98,99)
                        for i,(a,b) in enumerate(zip(local,source)) if a!=b),path.name)
                else:
                    require(local==source,path.name)
    expected={k:v[0] for k,v in orig.items()}
    for path in (root/"sender").glob("*.db"):
        with closing(readonly(path)) as db:
            for n,body in db.execute("select n,body from pending"):
                expected[path.stem,n]=hashlib.sha256(json.dumps(json.loads(body),sort_keys=True).encode()).hexdigest()
    with closing(readonly(root/"replayedB/restart/receiver.db")) as db:
        replay=read_receipts(db)
        require(expected=={k:v[0] for k,v in replay.items()},"replay mismatch")
    return dict(raw=len(orig),replayed=len(replay),duplicate_copies=sum(c-1 for _,c in replay.values()),
                trailing_zero_bytes=len(raw)-len(cleaned))


def timing(root,rows):
    late=[]
    for row in rows:
        path=root/"sender"/(row["run"]+".jsonl")
        journal=records(path)
        with closing(readonly(path.with_suffix(".db"))) as db:
            require(db.execute("PRAGMA integrity_check").fetchone()[0]=="ok","sender db")
        require(abs(journal[-1]["epoch"]-journal[0]["epoch"]-journal[-1]["t"])<.05,"clock step")
        ack={e["n"]:e["at"] for e in reversed(journal) if e["event"]=="ack"}
        tx={e["n"]:e["t"] for e in reversed(journal) if e["event"]=="dispatch"}
        require(all(tx[n]-.01 <= t <= journal[-1]["t"] for n,t in ack.items()),"ACK timing")
        with closing(readonly(root/"receiver/receiver.db")) as db:
            rx=dict(db.execute("SELECT n,epoch FROM receipts WHERE run=?",(row["run"],)))
        # Diagnostic only. Two host clocks, and 'dispatch' is logged just after publish.
        if rx and ack:
            offset_hi=min(rx[n]-journal[0]["epoch"]-tx[n] for n in rx)
            offset_lo=max(rx[n]-journal[0]["epoch"]-ack[n] for n in ack)
            for n in rx.keys()-ack.keys():
                late.append(dict(policy=row["policy"],block=row["repeat"],seq=n,
                            nominal_after_end_ms=round((rx[n]-journal[-1]["epoch"])*1000,1),
                            estimated_offset_ms=[round(offset_lo*1000,1),round(offset_hi*1000,1)]))
    return late


def sensitivity(d,rows):
    delays={}
    for r in rows:
        events=records(d/"sender"/(r["run"]+".jsonl"))
        ack={e["n"]:e["at"] for e in reversed(events) if e["event"]=="ack"}
        delays[r["repeat"],r["policy"]]=[ack.get(i,float("inf"))-i/4 for i in [*range(39,50),*range(63,67)]]
    arms=["fifo","priority","adaptive"]
    clean=sorted(set(range(1,13))-{r["repeat"] for r in rows if r["timeouts"]})
    def count(blocks,limit):
        return [sum(t<=limit for i in blocks for t in delays[i,p]) for p in arms]
    results={str(t):count(range(1,13),t) for t in (.5,1,1.5,2,2.5,3,5,8,10)}
    clean_counts=count(clean,2)
    return dict(order=arms,alarm_counts_per_deadline=results,timeout_free_blocks=clean,
                timeout_free_alarm_counts=clean_counts,
                min_margin_ms=round(1000*min(abs(t-2) for v in delays.values() for t in v),3))


def run(data):
    original=data/"resilience"
    current=data/"study8/study"
    print("Matching archive entries",check_archives(data))
    print("Monitoring",monitor(data/"physical-20261223/matrix"))
    print("Recovery",old_recovery(original))
    require(scores(evaluate())==json.loads((original/"forecast.json").read_text()),"forecast drift")
    resources={k:table(original/k/"resources.csv") for k in ("sender","receiver")}
    with closing(readonly(original/"receiver/receiver.db")) as db:
        old=[audit(path,db,resources) for path in (original/"sender").glob("*.jsonl")]
    require(len(old)==18,"old coverage")
    for root,rows in [(original,old),(current,load(current))]:
        for r in table(root/"trials.csv"):
            row=next(i for i in rows if i["run"]==r["run"])
            require(all(str(v if v is not None else "")==r[k] for k,v in row.items()),"trial drift")
        print(root.name,"stored but unconfirmed",timing(root,rows))
    print("Sensitivity", json.dumps(sensitivity(current,rows)))
    check_published(data,original,old,current)
    recorder_checks(data/"study8/checks")
    interruption(data/"study8")


def check_published(data,original,old,current):
    evidence=Path(__file__).resolve().parents[1]/"evidence"
    with tempfile.TemporaryDirectory() as work:
        target=Path(work)/"deidentified"
        extract(current,target)
        for name in ("samples.csv","trials.csv"):
            require(table(target/name)==table(evidence/"ablation"/name)==table(data/"study8/extract"/name),
                    "ablation extract drift")
    def key(r):
        return r["profile"],r["policy"],int(r["repeat"])
    def same(expected,actual):
        require(all(str(actual[k] if actual[k] is not None else "")==v for k,v in expected.items()),"extract drift")
    matrix={(r["case"],r["repeat"]):r for r in table(data/"physical-20261223/matrix/runs.csv")}
    for row in table(evidence/"monitoring.csv"):
        same(row,matrix[row["case"],row["repeat"]])
    full={key(r):r for r in old}
    for row in table(evidence/"scheduling.csv"):
        same(row,full[key(row)])
    samples={(key(r),int(r["n"])):r for r in table(evidence/"samples.csv")}
    require(len(samples)==1440,"sample count")
    with closing(readonly(original/"receiver/receiver.db")) as db:
        for k,r in full.items():
            rid=r["run"]
            journal=records(original/"sender"/(rid+".jsonl"))
            acks={e["n"]:e["at"] for e in reversed(journal) if e["event"]=="ack"}
            skipped={e["n"] for e in journal if e["event"]=="skipped"}
            received={n for n, in db.execute("SELECT n FROM receipts WHERE run=?",(rid,))}
            with closing(readonly(original/"sender"/(rid+".db"))) as sender:
                pending={n for n, in sender.execute("SELECT n FROM pending")}
            for n in range(80):
                row=samples[k,n]
                require([int(row[col]) for col in ("received","pending","skipped")]==
                        [n in received,n in pending,n in skipped], "sample classification")
                require((float(row["ack_s"]) if row["ack_s"] else None)==acks.get(n),"ack extract")
    print("Both evidence sets agree with raw journals and independent receipt databases")


def recorder_checks(d):
    for index in ("cost1","cost2"):
        root=d/index
        before,after=[json.loads((root/(name+".json")).read_text()) for name in ("before","after")]
        require(before["state"]=="running" and after["state"]=="interrupted" and
                before["id"]==after["id"] and len(before["evidence"])>=2 and
                before["evidence"]==after["evidence"][:len(before["evidence"])],"recorder prefix")
    rows=table(root/"cost.csv")
    require(rows==table(Path(__file__).resolve().parents[1]/"evidence/ablation/recorder-cost.csv"),"cost drift")
    typed=[dict(block=int(r["block"]),enabled=r["enabled"]=="True",cpu_pct=float(r["cpu_pct"]),
                peak_rss_mib=float(r["peak_rss_mib"]),bytes=int(r["bytes"])) for r in rows]
    require(len(typed)==8,"overhead coverage")
    raw=[json.loads(f.read_text()) for f in root.glob("????????-*.json")]
    require(len(raw)==8,"cost records")
    for row,report in zip(typed,sorted(raw,key=lambda r:r["started"]),strict=True):
        probes=[e for e in report["evidence"] if e["kind"]=="probe"]
        require(report["state"]=="completed" and len(probes)==12 and
                all(e["http_status"]==200 and (e.get("recorder_cpu_usec") is not None)==row["enabled"]
                    for e in probes) and len(json.dumps(probes,separators=(",",":")).encode())==row["bytes"],
                "cost inputs")
    pairs=paired(typed)
    summary=json.loads((root/"overhead.json").read_text())
    require(summary["on_minus_off"]==pairs and all(median(p[k] for p in pairs)==v for k,v in summary["median"].items()),
            "cost differences")
    print("Recovery prefixes and four paired cost comparisons verified")


def interruption(root):
    for side in "AB":
        with closing(readonly(root/side/"soak24/soak.db")) as db:
            require(db.execute("pragma integrity_check").fetchone()[0]=="ok","observer integrity")
            rows=db.execute("select slot, epoch, body from samples order by slot").fetchall()
            require([r[0] for r in rows]==list(range(len(rows))),"missing observer slots")
            print(side,len(rows),Counter((r["api"],r.get("sensor")) for r in (json.loads(row[2]) for row in rows)))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data",type=Path,default=Path("run-data"),nargs="?")
    run(parser.parse_args().data)
