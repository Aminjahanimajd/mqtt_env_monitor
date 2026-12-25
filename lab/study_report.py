"""Validate independent board archives and produce a self-contained paired report."""
import argparse
import hashlib
import csv
import json
from contextlib import closing
from pathlib import Path
from statistics import median

from lab.ablation import ARMS, PREFIX, SEED, design, factorial_design
from lab.campaign import POLICIES as SIX
from lab.compare import audit, readonly, require
from lab.resilience import N, PERIOD, END

MEASURES = ("alarm_timely", "routine_timely", "received", "pending", "duplicates",
            "sender_cpu_pct", "receiver_cpu_pct", "sender_peak_rss_mib",
            "receiver_peak_rss_mib", "sender_peak_temp_c", "receiver_peak_temp_c")


def check_run(events, factorial=False):
    """Check policy selection from the actual journal, independently of SQL ordering."""
    meta = events[0]
    policy = meta["policy"]
    require(policy in (SIX if factorial else ARMS) and meta["capacity"] == 5 and meta["profile"] == "scarce",
            "unexpected policy or budget")
    queue = {}
    seen = set()
    streak = 0
    prior = 0
    for event in events:
        t = event["t"]
        require(t >= prior, "non-monotonic log")
        prior = t
        kind = event["event"]
        if kind == "sample":
            queue[event["n"]] = event["alarm"]
        elif kind == "ack":
            require(event["n"] in seen, "ack before dispatch")
            queue.pop(event["n"], None)
        elif kind == "dispatch":
            n = event["n"]
            require(n in queue, "item not queued")
            urgent = [seq for seq in queue if queue[seq]]
            # Replay eligibility from post-debit balance and journal order.
            held = policy in ("adaptive","reserve","both") and event["left"]<2 and t<20
            pool = urgent if held else list(queue)
            require(pool,"reserve violated")
            if policy == "edf":
                expected = min(pool,key=lambda k:(k*PERIOD+(2 if queue[k] else 5),k))
            elif policy in ("fifo","reserve"):
                expected = min(pool)
            else:
                prefer_alarm = policy!="wrr" or streak<3
                preferred = [k for k in pool if queue[k]==prefer_alarm]
                expected = min(preferred or pool)
            require(n==expected,"queue discipline violated")
            streak = streak+1 if queue[n] else 0
            seen.add(n)
    require(events[-1]["event"] == "end" and prior >= END, "truncated trial")
    # Time to confirm every reading scheduled during the deliberate disconnect.
    # This differs from time to first new post-restore ACK.
    restored = next(r["t"] for r in events if r["event"] == "restore")
    outage = {n for n in range(N) if 5 <= n*PERIOD < 11}
    for event in events:
        if event["event"] == "ack" and event["n"] in outage:
            outage.remove(event["n"])
            if not outage:
                return round(1000*(event["at"]-restored), 1)
    return None


def load(root, smoke=False, factorial=False, seed=SEED):
    for wal in root.glob("*/*.db-wal"):
        require(wal.stat().st_size == 0, "archive still has uncheckpointed WAL")
    resources = {}
    plans = []
    for side in ("sender", "receiver"):
        plans.append(json.loads((root/side/"design.json").read_text()))
        with (root/side/"resources.csv").open(newline="") as src:
            resources[side] = list(csv.DictReader(src))
    plan = plans[0]
    for key in ("seed", "orders", "topic", "sources", "sample_period_s", "alarm_deadline_s"):
        require(plan[key] == plans[1][key], "mismatched "+key)
    orders = [["priority"]] if smoke else (factorial_design(seed) if factorial else [list(x) for x in design(seed)])
    topic = PREFIX + ("smoke/" if smoke else "study/")
    if factorial:
        topic += "factorial/"
        for name in ("ablation.py","resilience.py","campaign.py"):
            code = Path(__file__).with_name(name).read_bytes().replace(b"\r\n",b"\n")
            require(hashlib.sha256(code).hexdigest()==plan["sources"][name],"source mismatch "+name)
    require(plan["orders"] == orders and plan["topic"] == topic and plan["seed"] == seed,
            "unexpected trial design")
    require(plan["sample_period_s"]==PERIOD and plan["alarm_deadline_s"]==2,
            "timing plan mismatch")
    rows = []
    with closing(readonly(root/"receiver/receiver.db")) as db:
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "receiver integrity")
        for path in (root/"sender").glob("*.jsonl"):
            events = [json.loads(line) for line in path.read_text().splitlines()]
            require(events and events[0].get("topic") == topic, "wrong study topic")
            drain = check_run(events,factorial)
            row = audit(path, db, resources)
            row["outage_batch_ack_ms"] = drain
            row["epoch"] = events[0]["epoch"]
            require(abs(events[-1]["epoch"]-row["epoch"]-events[-1]["t"])<0.25,
                    "wall clock jump during trial")
            require(row["received"]<=N and row["alarms"]==15,"unexpected sample count")
            for side in resources:
                require(row[side+"_samples"] >= 20, "incomplete resource capture")
            rows.append(row)
        ids = {x[0] for x in db.execute("select distinct run from receipts")}
        require(ids <= {row["run"] for row in rows}, "unknown run in receiver")
    rows.sort(key=lambda r:r["epoch"])
    require([(r["repeat"], r["policy"]) for r in rows] ==
            [(n,p) for n,order in enumerate(orders,1) for p in order], "incomplete or reordered study")
    return rows


def write_csv(path, rows):
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def summarize(rows):
    groups = {p:[r for r in rows if r["policy"] == p] for p in ARMS}
    pairs = []
    for a,b in zip(ARMS, ARMS[1:]):
        for left,right in zip(groups[a], groups[b], strict=True):
            require(left["repeat"] == right["repeat"], "unmatched block")
            pairs.append({"block":left["repeat"], "contrast":b+" minus "+a,
                          **{k:round(right[k]-left[k], 4) for k in MEASURES}})
    return groups,pairs


def build(root):
    rows = load(root)
    groups,pairs = summarize(rows)
    write_csv(root/"trials.csv",rows)
    write_csv(root/"paired.csv",pairs)
    sections = []
    for policy,group in groups.items():
        total = lambda k: sum(r[k] for r in group)
        alarms = total("alarm_timely")
        sections.append(f"""<article><h2>{policy.title()}</h2>
          <strong>{alarms} / {total('alarms')}</strong> alarms within 2 s
          <meter value="{alarms}" max="{total('alarms')}"></meter>
          <p>Routine on time <b>{total('routine_timely')} / {65*len(group)}</b></p>
          <p>Confirmed by cutoff <b>{total('acked')} / {N*len(group)}</b></p>
          <p>Stored eventually <b>{total('received')} / {N*len(group)}</b></p>
          <p>Still queued <b>{total('pending')}</b> &middot; extra copies <b>{total('duplicates')}</b></p>
          <p>Outage batch fully acknowledged in {sum(r['outage_batch_ack_ms'] is not None for r in group)} of {len(group)} trials</p></article>""")
    data = ""
    for contrast in dict.fromkeys(p["contrast"] for p in pairs):
        for k in MEASURES[:4]:
            vals = [p[k] for p in pairs if p["contrast"]==contrast]
            data += f"<tr><td>{contrast}</td><td>{k.replace('_',' ')}</td><td>{median(vals):+g}</td><td>{min(vals):+g} to {max(vals):+g}</td></tr>"
    effects = []
    for contrast in dict.fromkeys(p["contrast"] for p in pairs):
        changes = [p["alarm_timely"] for p in pairs if p["contrast"] == contrast]
        effects.append(f"<p><b>{contrast.capitalize()}</b> &middot; {sum(x>0 for x in changes)} improvements, "
                       f"{changes.count(0)} ties and {sum(x<0 for x in changes)} declines in timely alarms.</p>")
    resources = ""
    for p,group in groups.items():
        for side in ("sender","receiver"):
            values = lambda k:[r[side+"_"+k] for r in group]
            resources += (f"<tr><td>{p} &middot; {side}</td><td>{median(values('cpu_pct')):.2f}%</td>"
                          f"<td>{max(values('peak_rss_mib')):.2f} MiB</td>"
                          f"<td>{max(values('peak_temp_c')):.1f} °C</td>"
                          f"<td>{sum(values('throttle_samples'))}</td></tr>")
    template = Path(__file__).with_name("study.html").read_text(encoding="utf-8")
    (root/"study.html").write_text(template.replace("<!--CARDS-->","".join(sections))
        .replace("<!--EFFECTS-->","".join(effects)).replace("<!--DATA-->",data).replace("<!--RESOURCES-->",resources),encoding="utf-8")
    for policy,group in groups.items():
        print(policy, {k:sum(r[k] for r in group) for k in MEASURES[:5]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--smoke",action="store_true")
    args = parser.parse_args()
    if args.smoke:
        print(load(args.root, True))
    else:
        build(args.root)
