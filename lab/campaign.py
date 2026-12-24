"""Paired, synthetic stop-and-wait policy experiment. Times in milliseconds."""
import csv
import hashlib
import itertools
import json
import random
from pathlib import Path

POLICIES = ("fifo", "priority", "reserve", "both", "edf", "wrr")
PLAN = dict(seeds=list(range(8100, 8132)), rates=[2, 4, 6], supply=[3, 4, 6, "optical"],
            outage=[0, 3000, 6000], network=["clean", "variable"], policies=POLICIES,
            deadlines=[100, 500, 1000, 2000, 5000, 8000], primary_ms=2000,
            hypothesis="Reservation changes on-time alarm share under priority, two-sided",
            contrasts=["both-priority", "priority-fifo", "reserve-fifo", "interaction",
                       "both-edf", "both-wrr"], unit="seed mean across all conditions",
            ordinary="confirmed fraction before 24s", bootstrap=10000, permutations=20000)


def optical(seed):
    """Two-hop BB84-like basis filtering model. No secret keys or security rate."""
    rng = random.Random(seed)
    hops = []
    for km in (15, 40):
        trace = []
        for second in range(24):
            loss = .2 * km + 2 + rng.uniform(-1, 1)
            signal = .45 * .18 * 10 ** (-loss / 10)
            # Poisson illumination, independent dark clicks, uniform basis choice.
            import math
            p = 1 - math.exp(-signal)
            import numpy as np
            gen = np.random.default_rng([seed, km, second])
            photons = int(gen.binomial(200000, p))
            dark = int(gen.binomial(200000 - photons, .00001))
            matched = int(gen.binomial(photons, .5))
            noise = int(gen.binomial(dark, .5))
            errors = int(gen.binomial(matched, .015) + gen.binomial(noise, .5))
            trace.append(dict(km=km, second=second, loss_db=loss, detected=photons+dark,
                              sifted=matched+noise, errors=errors))
        hops.append(trace)
    # No inter-hop carry. One abstract credit for every 256 sifted bits on both hops.
    return hops, [min(x["sifted"] for x in pair)//256 for pair in zip(*hops)]


def workload(seed, rate):
    rng = random.Random(seed * 100 + rate)
    count = 20 * rate
    alarms = set()
    for _ in range(rng.randint(1, 4)):
        start = rng.randrange(count)
        alarms.update(range(start, min(count, start+rng.randint(1, 7))))
    return [(n*1000//rate, n in alarms) for n in range(count)]


def choose(queue, jobs, policy, budget, now, streak):
    held = policy in ("reserve", "both") and budget <= 2 and now < 20000
    eligible = [n for n in queue if not held or jobs[n][1]]
    if not eligible:
        return None
    if policy == "edf":
        return min(eligible, key=lambda n: jobs[n][0]+(2000 if jobs[n][1] else 5000))
    if policy in ("priority", "both", "wrr"):
        prefer = policy != "wrr" or streak < 3
        return min(eligible, key=lambda n: jobs[n][1] != prefer)
    return eligible[0]


def run(jobs, policy, supply, outage, network, seed):
    pending, attempts, confirmed, stored = [], {}, {}, set()
    now = index = streak = timeouts = 0
    tick, budget = 1, 5
    events = []
    while now < 24000:
        while tick*1000 <= now:
            if not 5000 <= tick*1000 < 5000+outage:
                budget = min(5, budget+supply[tick])
            tick += 1
        while index < len(jobs) and jobs[index][0] <= now:
            pending.append(index)
            index += 1
        n = None
        if budget and not (5000 <= now < 5000+outage or 14000 <= now < 15000):
            n = choose(pending, jobs, policy, budget, now, streak)
        if n is None:
            now = min(tick*1000, jobs[index][0] if index < len(jobs) else 24000)
            continue
        alarm = jobs[n][1]
        streak = streak+1 if alarm else 0
        budget -= 1
        attempts[n] = attempts.get(n, 0)+1
        rng = random.Random(f"{seed}/{n}/{attempts[n]}")
        rtt, lost, acklost = (40, False, False) if network == "clean" else (
            rng.randint(15, 220), rng.random() < .05, rng.random() < .05)
        arrival = None if lost else now+rtt//2
        ack = None if lost or acklost else now+rtt
        events.append([n, now, arrival, ack])
        if arrival is not None and arrival <= 24000:
            stored.add(n)
        if ack is None:
            timeouts += int(now+800 <= 24000)
            now += 800
        else:
            now = ack
            if now <= 24000:
                confirmed[n] = now-jobs[n][0]
                pending.remove(n)
    alarms = {i for i, (_, a) in enumerate(jobs) if a}
    return dict(alarms=len(alarms), ordinary=len(jobs)-len(alarms), stored=len(stored),
                confirmed=len(confirmed), ordinary_ok=len(confirmed.keys()-alarms),
                timeouts=timeouts, attempts=len(events),
                **{f"d{d}":sum(confirmed.get(i, 99999)<=d for i in alarms)
                   for d in PLAN["deadlines"]}), events


def analyse(rows):
    import numpy as np
    groups = {}
    for row in rows:
        counts = groups.setdefault((row["seed"], row["policy"]), [])
        counts.append(row["d2000"]/row["alarms"])
    a,b,c,d,e,f = [np.array([np.mean(groups[s,p]) for s in PLAN["seeds"]])
                   for p in POLICIES]
    rng = np.random.default_rng(625)
    results = {}
    for name, diff in zip(PLAN["contrasts"], (d-b,b-a,c-a,d-b-c+a,d-e,d-f)):
        boot = rng.choice(diff, (PLAN["bootstrap"], len(diff))).mean(axis=1)
        flips = rng.choice([-1,1], (PLAN["permutations"],len(diff)))
        p = (1+np.sum(abs((flips*diff).mean(axis=1)) >= abs(diff.mean())-1e-14))/(len(flips)+1)
        results[name] = dict(pp=100*diff.mean(), ci95_pp=list(100*np.quantile(boot,[.025,.975])),
                             p=float(p), positive=int(sum(diff>0)), negative=int(sum(diff<0)))
    prev = 0
    for i, item in enumerate(sorted(results.values(),key=lambda x:x["p"])):
        prev = item["holm"] = min(1,max(prev,(len(results)-i)*item["p"]))
    return results


def campaign(root):
    root = Path(root)
    root.mkdir(exist_ok=False, parents=True)
    (root/"plan.json").write_text(json.dumps(PLAN,indent=2))
    rows = []
    import gzip
    with gzip.open(root/"events.jsonl.gz","wt") as log, (root/"links.jsonl").open("w") as links:
        for seed in PLAN["seeds"]:
            hops, credits = optical(seed)
            print(json.dumps(dict(seed=seed,hops=hops,credits=credits)),file=links)
            cases = list(itertools.product(PLAN["rates"], PLAN["supply"], PLAN["outage"],
                                           PLAN["network"], POLICIES))
            random.Random(seed).shuffle(cases)
            for rate, supply, outage, network, policy in cases:
                jobs = workload(seed,rate)
                stats, events = run(jobs,policy,credits if supply=="optical" else [supply]*24,
                                    outage,network,seed)
                trial = len(rows)
                rows.append(dict(trial=trial,seed=seed,rate=rate,supply=supply,outage=outage,
                                 network=network,policy=policy,**stats))
                print(json.dumps([trial,jobs,events],separators=(",",":")),file=log)
    with (root/"trials.csv").open("w") as out:
        writer = csv.DictWriter(out,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    (root/"effects.json").write_text(json.dumps(analyse(rows),indent=2))

