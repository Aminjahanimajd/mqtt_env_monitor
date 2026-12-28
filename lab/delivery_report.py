"""Check both independent ledgers before publishing any experiment summary."""

import argparse
import csv
import itertools
import json
import math
from pathlib import Path
from statistics import median

from .paired import faults, policies, merged


def index(path, role):
    data = {}
    for line in Path(path).read_text().splitlines():
        r = json.loads(line)
        key = (r["block"], r["fault"], r["policy"])
        if key in data or r["role"] != role or int(r["flags"].split("=")[-1], 16) & 15:
            raise ValueError(
                f"Bad role, duplicate trial or active hardware warning {key}"
            )
        data[key] = r
    return data


def reconcile(s, r):
    if any(
        s[k] != r[k] for k in ("uid", "target", "order", "block", "fault", "policy")
    ):
        raise ValueError("Unmatched trial")
    for trial in (s, r):
        times = [trial[name] for name in ("target", "onset", "restored")]
        if not all(math.isfinite(t) for t in times) or times != sorted(times):
            raise ValueError("Invalid trial timeline")
    for seq, born, attempts, ack in s["rows"]:
        if (
            any(type(v) is not int for v in (seq, born, attempts))
            or seq <= 0
            or born <= 0
            or attempts < 0
            or (ack is not None and type(ack) is not int)
        ):
            raise ValueError("Invalid sender counters")
    for entry in r["rows"]:
        if any(type(v) is not int or v < 0 for v in entry):
            raise ValueError("Invalid receiver counters")
    sent = {(i, t): (attempts, ack) for i, t, attempts, ack in s["rows"]}
    stored = {(i, t): (arrival, copies) for i, t, arrival, copies in r["rows"]}
    acked = {k for k, (_, ack) in sent.items() if ack is not None}
    if (
        len(sent) != len(s["rows"])
        or len(stored) != len(r["rows"])
        or not acked <= stored.keys() <= sent.keys()
    ):
        raise ValueError("Ledger identity mismatch")
    if len({k[0] for k in sent}) != len(sent) or any(c < 1 for _, c in stored.values()):
        raise ValueError("Invalid IDs or copy counts")
    ms = [(sent[k][1] - k[1]) / 1e6 for k in acked]
    if any(t < 0 for t in ms):
        raise ValueError("Clock reversal")
    fault = s["fault"]
    source = s if fault in ("broker", "publisher") else r
    base = source["target"]
    release = source["restored"]
    first = [
        v[1] / 1e9 - release for v in sent.values() if v[1] and v[1] / 1e9 >= release
    ]
    return dict(
        block=s["block"],
        run=s["uid"],
        fault=fault,
        policy=s["policy"],
        issued=len(sent),
        stored=len(stored),
        confirmed=len(acked),
        pending=len(sent) - len(acked),
        extra_arrivals=sum(c - 1 for _, c in stored.values()),
        attempts=sum(n for n, _ in sent.values()),
        median_confirm_ms=round(median(ms), 3) if ms else "",
        within_500ms=sum(t <= 500 for t in ms),
        fault_start_s=round(source["onset"] - base, 4) if fault != "baseline" else "",
        release_s=round(release - base, 4) if fault != "baseline" else "",
        next_ack_ms=round(min(first) * 1000, 3)
        if first and fault != "baseline"
        else "",
        sender_mC=s["temp"],
        receiver_mC=r["temp"],
    )


def report(tx, rx, blocks):
    a = index(tx, "sender")
    b = index(rx, "receiver")
    required = set(itertools.product(range(blocks), faults, policies))
    if set(a) != required or set(b) != required:
        raise ValueError("Incomplete matrix")
    studies = {}
    for key in required:
        block, fault, _ = key
        trial = a[key]
        if trial["policy"] == "split":
            receiver = b[key]
            for part in ("primary_rows", "standby_rows"):
                rows = receiver.get(part)
                if not isinstance(rows, list) or len({r[0] for r in rows}) != len(rows):
                    raise ValueError("Invalid recorder component")
                if any(
                    len(r) != 4
                    or any(type(v) is not int or v < 0 for v in r)
                    or r[3] < 1
                    for r in rows
                ):
                    raise ValueError("Invalid component counters")
            union = merged(receiver["primary_rows"], receiver["standby_rows"])
            if [list(r) for r in union] != receiver["rows"]:
                raise ValueError("Recorder union mismatch")
        if sorted(trial["order"]) != sorted(policies):
            raise ValueError("Invalid channel order")
        signature = (trial["uid"], trial["order"], trial["target"])
        if studies.setdefault((block, fault), signature) != signature:
            raise ValueError("Unmatched channels within a trial")
        if sorted(row[0] for row in trial["rows"]) != list(range(1, 25)):
            raise ValueError("Incomplete issued sequence")
    if len({v[0] for v in studies.values()}) != len(studies):
        raise ValueError("Trial identifier reused across scenarios")
    return [reconcile(a[k], b[k]) for k in sorted(required)]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("tx")
    p.add_argument("rx")
    p.add_argument("csv")
    p.add_argument("--blocks", type=int, default=5)
    args = p.parse_args()
    rows = report(args.tx, args.rx, args.blocks)
    with open(args.csv, "x", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
