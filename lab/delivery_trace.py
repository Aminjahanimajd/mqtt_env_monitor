"""Export synthetic study timings relative to each trial's scheduled origin."""

import argparse
import csv

from .delivery_report import index, report


def samples(sender, receiver):
    records = {(i, t): (arrive, n) for i, t, arrive, n in receiver["rows"]}
    origin = int(sender["target"] * 1e9)
    for seq, t, attempts, ack in sorted(sender["rows"]):
        _, copies = records.get((seq, t), (None, 0))
        yield dict(
            run=sender["uid"],
            policy=sender["policy"],
            sequence=seq,
            issued_relative_us=round((t - origin) / 1e3),
            attempts=attempts,
            arrival_count=copies,
            confirmation_us=round((ack - t) / 1e3) if ack is not None else "",
        )


def component_counts(sender, receiver):
    primary = {(i, t): n for i, t, _, n in receiver["primary_rows"]}
    standby = {(i, t): n for i, t, _, n in receiver["standby_rows"]}
    for seq, born, *_ in sorted(sender["rows"]):
        yield dict(
            run=sender["uid"],
            sequence=seq,
            primary=primary.get((seq, born), 0),
            standby=standby.get((seq, born), 0),
        )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("tx")
    p.add_argument("rx")
    p.add_argument("csv")
    p.add_argument("--copies", help="Output per-recorder counts for a split campaign")
    args = p.parse_args()
    report(args.tx, args.rx, 5)
    a = index(args.tx, "sender")
    b = index(args.rx, "receiver")
    if args.copies:
        keys = [key for key in sorted(a) if key[2] == "split"]
        if not keys:
            p.error("No split channel")
        with open(args.copies, "x", newline="") as out:
            writer = csv.DictWriter(
                out, fieldnames=["run", "sequence", "primary", "standby"]
            )
            writer.writeheader()
            for key in keys:
                writer.writerows(component_counts(a[key], b[key]))
    with open(args.csv, "x", newline="") as stream:
        w = csv.DictWriter(
            stream,
            fieldnames=[
                "run",
                "policy",
                "sequence",
                "issued_relative_us",
                "attempts",
                "arrival_count",
                "confirmation_us",
            ],
            lineterminator="\n",
        )
        w.writeheader()
        for k in sorted(a):
            w.writerows(samples(a[k], b[k]))


if __name__ == "__main__":
    main()
