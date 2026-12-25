"""Independent check of the sanitized shared tables with the standard library."""
import csv
from collections import Counter
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).parent
POLICIES = ("fifo", "priority", "reserve", "both", "edf", "wrr")


def table(name):
    with (ROOT/name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def main():
    rows = table("trials.csv")
    totals = table("summary.csv")
    check(Counter((int(r["repeat"]),r["policy"]) for r in rows) ==
          Counter((b,p) for b in range(1,13) for p in POLICIES),"trial design")
    check([r["policy"] for r in totals]==list(POLICIES),"policy order")
    for policy in POLICIES:
        arm = [r for r in rows if r["policy"]==policy]
        check(Counter(i%6 for i,r in enumerate(rows) if r["policy"]==policy)==
              Counter({i:2 for i in range(6)}),"position balance")
        for r in arm:
            counts = [int(r[f"alarm_{t}ms"]) for t in (100,500,1000,1500,2000,3000,5000,8000)]
            check(int(r["alarms"])==15 and int(r["generated"])==80 and counts==sorted(counts)
                  and 0<=counts[0]<=counts[-1]<=15 and counts[4]==int(r["alarm_timely"]),
                  "deadline sweep")
            check(int(r["acked"])+int(r["pending"])==80 and
                  int(r["alarm_timely"])<=int(r["acked"])-int(r["ordinary_acked"])<=15 and
                  int(r["acked"])<=int(r["received"])<=80 and
                  int(r["received"])+int(r["duplicates"])<=int(r["attempts"]),"conservation")
        total = next(r for r in totals if r["policy"]==policy)
        for k,v in total.items():
            if k!="policy":
                check(int(v)==sum(int(r[k]) for r in arm),policy+" "+k)
        print(policy, total["alarm_timely"],"/ 180 on time,",total["ordinary_acked"],"/ 780 routine ACKs")
    html = (ROOT/"factorial.html").read_text(encoding="utf-8")
    embedded = json.loads(html.split("const data=",1)[1].split(";\n",1)[0])
    check([{k:str(v) for k,v in row.items()} for row in embedded["rows"]]==totals,"dashboard")
    pairs = table("paired.csv")
    for b in range(1,13):
        group = [r for r in rows if int(r["repeat"])==b]
        changes = [r for r in pairs if int(r["block"])==b]
        check(len(changes)==6,"pair count")
        for k in ("alarm_timely","routine_timely","ordinary_acked","timeouts","received"):
            a,p,r,both,e,w = [int(next(row[k] for row in group if row["policy"]==policy))
                              for policy in POLICIES]
            check({c["contrast"]:int(c[k]) for c in changes}=={
                "both-priority":both-p,"priority-fifo":p-a,"reserve-fifo":r-a,
                "interaction":both-p-r+a,"both-edf":both-e,"both-wrr":both-w},"paired differences")
    for effect in table("effects.csv"):
        values = [int(r["alarm_timely"]) for r in pairs if r["contrast"]==effect["contrast"]]
        check(len(values)==12 and round(sum(values)*100/180,3)==float(effect["effect_pp"]),
              "effect size")
    hours = table("observer-hours.csv")
    for board in "AB":
        series = [r for r in hours if r["board"]==board]
        check([int(r["hour"]) for r in series]==list(range(1,25)) and
              all(int(r["slots"])==360 and int(r["fresh"])+int(r["stale"])==360 for r in series),
              "observer coverage")
        print(board, sum(int(r["fresh"]) for r in series),"/ 8640 fresh")
    cost = table("recorder-cost.csv")
    check(len(cost)==8 and sum(int(r["observed_probes"]) for r in cost)==96,"probe count")
    for k in ("cpu_pct","peak_rss_mib","bytes"):
        pairs = {(r["block"],r["enabled"]):float(r[k]) for r in cost}
        print(k,"median change",round(median(pairs[b,"True"]-pairs[b,"False"] for b in "1234"),5))
    print("Shared tables agree. This check does not authenticate the original devices.")


if __name__=="__main__":
    main()
