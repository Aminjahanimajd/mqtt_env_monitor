"""Check the published summaries against de-identified sample timings. Python 3.11+."""
from collections import Counter, defaultdict
from pathlib import Path
import csv
from math import ceil

HERE = Path(__file__).resolve().parent


def read(name):
    with (HERE/name).open(encoding="utf-8",newline="") as file:
        return list(csv.DictReader(file))


def check(ok, where):
    if not ok:
        raise ValueError(where)


runs = read("monitoring.csv")
check(Counter((r["case"],r["repeat"]) for r in runs) ==
      Counter((case,str(i)) for case in ("normal","telemetry","reserve","service","link")
              for i in range(1,4)), "monitoring design")
check(all(r["check"] == "ok" for r in runs), "monitoring checks")
for key, count in (("planned",675),("matched",627),("accepted",627),("skipped",48),
                   ("probes",720),("read_503",48),("status_503",48),("low",48),("buffered",48)):
    check(sum(int(r[key]) for r in runs)==count, key)
print("Monitoring: 15 trials and 627 matched receipts")

def group(row):
    return row["profile"],row["policy"],row["repeat"]


samples = defaultdict(list)
for row in read("samples.csv"):
    samples[group(row)].append(row)
design = Counter((s,p,str(i)) for s in ("ample","scarce") for p in ("direct","fifo","adaptive")
                 for i in range(1,4))
trials = read("scheduling.csv")
check(Counter(map(group,trials)) == design and set(samples) == set(design), "scheduling design")
totals = defaultdict(Counter)
for trial in trials:
    key = group(trial)
    rows = samples[key]
    check(sorted(int(r["n"]) for r in rows) == list(range(80)), key)
    counts = Counter()
    delays = []
    for r in rows:
        n = int(r["n"])
        alarm = 39 <= n <= 49 or 63 <= n <= 66
        check(int(r["alarm"]) == alarm, (key,n))
        counts["alarms"] += alarm
        for field in ("received","pending","skipped"):
            check(r[field] in ("0","1"),(key,n,field))
            counts[field] += int(r[field])
        check(sum(int(r[f]) for f in ("received","pending","skipped")) == 1,(key,n))
        if r["ack_s"]:
            delay = float(r["ack_s"]) - n/4
            check(delay >= 0 and r["received"] == "1",(key,n,"ack"))
            delays.append(delay)
            counts["acked"] += 1
            if delay <= 2:
                counts["alarm_timely" if alarm else "routine_timely"] += 1
    for field in ("received","pending","skipped","alarms","acked","alarm_timely","routine_timely"):
        check(counts[field] == int(trial[field]),(key,field))
    check(round(1000*sorted(delays)[ceil(.95*len(delays))-1],1) == float(trial["p95_ack_ms"]),key)
    totals[key[:2]].update(counts)
for key, counts in sorted(totals.items()):
    print(*key, "stored",counts["received"],"timely alarms",counts["alarm_timely"],"pending",counts["pending"])
check(sum(c["received"] for c in totals.values()) == 1235,"total stored")
