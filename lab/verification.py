"""Independent, read-only rechecks for stability and isolated recorder evidence."""
from contextlib import closing
import csv
from itertools import groupby
import json
from pathlib import Path
from statistics import median
from uuid import UUID

from lab.compare import readonly, require
from lab.recorder_checks import paired
from lab.soak import summarize
from lab.study_report import write_csv


def verify_cost(root):
    def get(name):
        return json.loads((root/(name+".json")).read_text())

    start, recovered = get("before"), get("after")
    require(start["state"]=="running" and start["id"]==recovered["id"] and
            recovered["state"]=="interrupted" and len(start["evidence"])>0 and
            recovered["evidence"][:len(start["evidence"])]==start["evidence"],"recovery")
    require(get("restart")["restart_count"]==1,"restart count")
    with (root/"cost.csv").open() as stream:
        costs = list(csv.DictReader(stream))
    require(len(costs)==len({r["run"] for r in costs})==8,"unexpected cost runs")
    tested = []
    for i,entry in enumerate(costs):
        rid = entry["run"]
        require(str(UUID(rid))==rid,"non-canonical ID")
        with (root/(rid+".samples.csv")).open() as stream:
            raw = list(csv.DictReader(stream))
        require(len(raw)==int(entry["snapshots"])>=2 and len({r["start_ticks"] for r in raw})==1,
                "process continuity")
        stamp = [float(r["monotonic_s"]) for r in raw]
        cpu = [float(r["cpu_s"]) for r in raw]
        require(all(a<b for a,b in zip(stamp,stamp[1:])) and
                all(a<=b for a,b in zip(cpu,cpu[1:])),"counter regression")
        elapsed = stamp[-1]-stamp[0]
        require(elapsed==float(entry["duration_s"]) and elapsed>=12.2,"duration")
        saved = get(rid)
        probes = [p for p in saved["evidence"] if p["kind"]=="probe"]
        enabled = (False,True,True,False)[i%4]
        require(saved["state"]=="completed" and saved["id"]==rid and
                saved["summary"]["mqtt_received"]==0 and len(probes)==12 and
                all(p["http_status"]==200 and ("recorder_cpu_usec" in p)==enabled
                    for p in probes),"unmatched workload")
        counts = dict(block=1+i//2,enabled=enabled,observed_probes=len(probes),
                      memory_counter_samples=sum(p.get("recorder_memory_bytes") is not None for p in probes),
                      cpu_pct=round(100*(cpu[-1]-cpu[0])/elapsed,4),
                      peak_rss_mib=round(max(float(r["rss_mib"]) for r in raw),3),
                      bytes=len(json.dumps(probes,separators=(",",":")).encode()))
        require(all(str(v)==entry[k] for k,v in counts.items()),"cost discrepancy")
        tested.append(dict(**counts,snapshots=len(raw),duration_s=elapsed))
    diffs = paired(tested)
    require(diffs==get("overhead")["on_minus_off"],"pairing")
    require({k:median(row[k] for row in diffs) for k in ("bytes","peak_rss_mib","cpu_pct")}
            ==get("overhead")["median"],"median")
    return tested


def stability(root,slots=8640):
    """Report one row per board per elapsed hour and slot overlap."""
    hours = []
    stale = {}
    for board in ("a","b"):
        folder = root/board
        saved = json.loads((folder/"summary.json").read_text())
        with closing(readonly(folder/"soak.db")) as db:
            require(db.execute("PRAGMA integrity_check").fetchone()==("ok",),"database integrity")
            require(summarize(db,saved["updated_epoch"])==saved and saved["window_ended"]
                    and saved["planned"]==slots,"summary mismatch")
            samples = [(i,t,json.loads(d)) for i,t,d in
                       db.execute("SELECT slot,epoch,body FROM samples ORDER BY slot")]
        require(len(samples)==slots and all(i==j and 0<=t-saved["start_epoch"]-10*i<10
                                           for j,(i,t,r) in enumerate(samples)),"missing or late slots")
        stale[board] = {i for i,t,r in samples if r.get("sensor")=="stale"}
        for hour,items in groupby(samples,key=lambda item:item[0]//360):
            batch = [r for i,t,r in items]
            hours.append(dict(board=board.upper(),hour=hour+1,slots=len(batch),
                              api_ok=sum(r["api"]=="ok" for r in batch),
                              connected=sum(r.get("broker")=="connected" for r in batch),
                              fresh=sum(r.get("sensor")=="fresh" for r in batch),
                              stale=sum(r.get("sensor")=="stale" for r in batch),
                              unknown_gate=sum(r.get("gate")=="unknown" for r in batch),
                              peak_c=max((r["board_c"] for r in batch if r["board_c"] is not None),default=None),
                              firmware_flags=sum(r["throttle"] not in (None,"throttled=0x0") for r in batch)))
    return hours,len(stale["a"] & stale["b"])


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observer",type=Path)
    parser.add_argument("cost",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    hours,overlap = stability(args.observer)
    costs = verify_cost(args.cost)
    args.output.mkdir(exist_ok=True,parents=True)
    write_csv(args.output/"observer-hours.csv",hours)
    write_csv(args.output/"recorder-cost.csv",costs)
    print("Both stale in the same slot",overlap)
    print("Verified raw process snapshots",sum(c["snapshots"] for c in costs))
