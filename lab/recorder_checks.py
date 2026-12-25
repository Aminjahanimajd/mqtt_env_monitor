"""Linux-only tests of a disposable recorder. The normal recorder is never targeted."""
import argparse
import csv
import json
import os
from pathlib import Path
import statistics
import time
from urllib import request
from uuid import uuid4

API = "http://127.0.0.1:38082/runs"
HTTP = request.build_opener(request.ProxyHandler({}))


def api(rid="", enabled=None):
    url = API + ("/"+rid if rid else "")
    if enabled is None:
        req = request.Request(url)
    else:
        recipe = dict(name="Disposable recorder test", scenario="normal", duration=12,
                      interval=1, minimum_messages=0, recorder_resources=enabled)
        req = request.Request(url,method="PUT",data=json.dumps(recipe).encode(),
                              headers={"Content-Type":"application/json"})
    with HTTP.open(req,timeout=2) as res:
        return json.load(res)


def prepare(root):
    root.mkdir()
    if api():
        raise RuntimeError("Only a new, empty test instance may be used")
    rid = str(uuid4())
    api(rid,False)
    for _ in range(20):
        row = api(rid)
        if row["state"] == "running" and row["summary"]["observed_probes"] >= 2:
            (root/"before.json").write_text(json.dumps(row))
            print("Ready for isolated failure injection",flush=True)
            return
        time.sleep(.15)
    raise RuntimeError("No committed probes")


def verify(root):
    before=json.loads((root/"before.json").read_text())
    row=api(before["id"])
    if row["state"]!="interrupted" or row["evidence"][:len(before["evidence"])]!=before["evidence"]:
        raise RuntimeError("Interrupted state or committed evidence missing")
    if api(before["id"],False)["state"]!="interrupted":
        raise RuntimeError("Unexpected replay of interrupted job")
    (root/"after.json").write_text(json.dumps(row))
    print("Interrupted, committed prefix preserved and same-ID retry safe")


def sample(pid):
    # /proc/PID/stat after the parenthesized comm field starts at field 3.
    parts=Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()
    return ((int(parts[11])+int(parts[12]))/os.sysconf("SC_CLK_TCK"),
            int(parts[21])*os.sysconf("SC_PAGE_SIZE")/2**20, int(parts[19]))


def paired(rows):
    by_block={}
    for row in rows:
        mode = row["enabled"]
        pair=by_block.setdefault(row["block"],{})
        if mode in pair:
            raise ValueError("Duplicate arm")
        pair[mode]=row
    diffs=[]
    for block, pair in sorted(by_block.items()):
        if set(pair)!={True,False}:
            raise ValueError("Missing arm")
        diffs.append(dict(block=block, **{
            k:round(pair[True][k]-pair[False][k],4)
            for k in ("cpu_pct","peak_rss_mib","bytes")}))
    return diffs


def measure(root,pid):
    verify(root)
    rows=[]
    for i,enabled in enumerate([False,True,True,False]*2):
        time.sleep(1)
        rid=str(uuid4())
        cpu0,peak,identity=sample(pid)
        start=time.monotonic()
        raw = [[start, cpu0, peak, identity]]
        api(rid,enabled)
        while time.monotonic()-start < 12.2:
            time.sleep(.25)
            cpu1,rss,current=sample(pid)
            raw.append([time.monotonic(),cpu1,rss,current])
            if identity!=current:
                raise RuntimeError("Process changed")
            peak=max(peak,rss)
        seconds=raw[-1][0]-start
        with (root/(rid+".samples.csv")).open("x", newline="") as stream:
            writer=csv.writer(stream)
            writer.writerow(["monotonic_s","cpu_s","rss_mib","start_ticks"])
            writer.writerows(raw)
        row=api(rid)
        probes=[r for r in row["evidence"] if r["kind"]=="probe"]
        if (row["state"]!="completed" or len(probes)!=12 or row["summary"]["mqtt_received"] or
                any(r["http_status"]!=200 or
                    (r.get("recorder_cpu_usec") is not None)!=enabled or
                    ("recorder_memory_bytes" in r)!=enabled for r in probes)):
            (root/"invalid.json").write_text(json.dumps(row))
            raise RuntimeError("Unmatched input or incomplete capture")
        (root/(rid+".json")).write_text(json.dumps(row))
        item=dict(block=i//2+1,enabled=enabled,observed_probes=len(probes),
                  run=rid, snapshots=len(raw),duration_s=seconds,
                  memory_counter_samples=sum(r.get("recorder_memory_bytes") is not None for r in probes),
                  cpu_pct=round(100*(cpu1-cpu0)/seconds,4),peak_rss_mib=round(peak,3),
                  bytes=len(json.dumps(probes,separators=(",",":")).encode()))
        rows.append(item)
        with (root/"cost.csv").open("a",newline="") as out:
            writer=csv.DictWriter(out,fieldnames=item)
            if not i:
                writer.writeheader()
            writer.writerow(item)
        print(item,flush=True)
    delta=paired(rows)
    summary={k:statistics.median(d[k] for d in delta) for k in ("cpu_pct","peak_rss_mib","bytes")}
    (root/"overhead.json").write_text(json.dumps(dict(on_minus_off=delta,median=summary),indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--pid",type=int)
    args=parser.parse_args()
    if args.pid is None:
        prepare(args.root)
    else:
        measure(args.root,args.pid)
