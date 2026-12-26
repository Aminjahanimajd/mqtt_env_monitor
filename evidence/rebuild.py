"""Recount archived studies and reproduce the six-policy figure offline (Python 3.11+)."""
import argparse
import csv
from html import escape
from pathlib import Path
from statistics import median
import subprocess
import sys

HERE = Path(__file__).resolve().parent
NAMES = {"fifo": "FIFO", "priority": "Priority", "reserve": "Reserve only",
         "both": "Priority + reserve", "edf": "Earliest deadline", "wrr": "Weighted round robin"}
METRICS = (("alarm_500ms", 15, "Alarms by 0.5 s", "#995225"),
           ("alarm_2000ms", 15, "Alarms by 2 s", "#11655e"),
           ("ordinary_acked", 65, "Routine by cutoff", "#305498"))


def summarize(rows):
    groups = {name: {} for name in NAMES}
    for row in rows:
        arm, block = row["policy"], int(row["repeat"])
        if arm not in groups or not 1 <= block <= 12 or block in groups[arm]:
            raise ValueError("Unexpected or duplicate trial")
        if (row["profile"], int(row["alarms"]), int(row["generated"])) != ("scarce", 15, 80):
            raise ValueError("Unexpected workload")
        values = [int(row[k]) for k, *_ in METRICS]
        if not (0 <= values[0] <= values[1] <= 15 and 0 <= values[2] <= 65):
            raise ValueError("Invalid counts")
        groups[arm][block] = values
    if any(len(g) != 12 for g in groups.values()):
        raise ValueError("Incomplete blocks")
    return groups


def render(groups):
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 570" width="1080" height="570" role="img">',
           '<title>Alarm deadlines and routine confirmations across 72 trials</title>',
           '<rect width="1080" height="570" fill="#f6f8fc"/>',
           '<g font-family="DejaVu Sans,Arial,sans-serif" fill="#152942">']

    def label(x, y, value, size=16, weight=400):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}">{escape(str(value))}</text>')

    label(26, 38, "Which readings get through after reconnection?", 27, 700)
    label(26, 68, "Two Raspberry Pi 4 boards   /   Synthetic pump readings   /   Simulated key supply", 17)
    label(26, 115, "Queue policy", 17, 700)
    for j, (_, cap, title, color) in enumerate(METRICS):
        x = 259 + 268*j
        label(x, 115, title, 18, 700)
        label(x, 138, f"out of {12*cap}   |   range per trial", 14)
        for i, (arm, name) in enumerate(NAMES.items()):
            y = 178 + i*58
            if j == 0:
                label(26, y, name, 17, 600)
            counts = [v[j] for v in groups[arm].values()]
            label(x, y, sum(counts), 19, 700)
            label(x+77, y, f"{min(counts)} to {max(counts)} of {cap}", 15)
            for w, fill in [(221, "#dae2ed"), (221*sum(counts)/(12*cap), color)]:
                svg.append(f'<rect x="{x}" y="{y+9}" width="{w:.2f}" height="8" rx="3" fill="{fill}"/>')
    label(26, 523, "Bars start at zero. Each row covers 12 trials. The 0.5 s threshold is exploratory.", 16)
    label(26, 548, "Time runs from scheduled release to sender acknowledgement. Routine cutoff is 24 s after trial start.", 15)
    return "\n".join(svg + ["</g></svg>", ""])


def contrasts(groups):
    lines = ["metric,block," + "priority_reserve_minus_wrr"]
    for j, (metric, *_) in enumerate(METRICS):
        changes = [groups["both"][i][j] - groups["wrr"][i][j] for i in range(1, 13)]
        lines.extend(f"{metric},{i},{v}" for i, v in enumerate(changes, 1))
        print(metric, "total delta", sum(changes), "median", median(changes),
              "range", min(changes), max(changes), "positive/zero/negative",
              sum(v > 0 for v in changes), changes.count(0), sum(v < 0 for v in changes))
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="replace only the two derived exhibits")
    args = parser.parse_args()
    for script in ("verify.py", "factorial/recount.py"):
        subprocess.run([sys.executable, str(HERE / script)], check=True)
    with (HERE / "factorial/trials.csv").open(encoding="utf-8-sig", newline="") as stream:
        groups = summarize(csv.DictReader(stream))
    for name, result in [("deadlines.svg", render(groups)), ("paired-deadlines.csv", contrasts(groups))]:
        dest = HERE / "factorial" / name
        if args.write:
            dest.write_text(result, encoding="utf-8", newline="\n")
        elif result != dest.read_text(encoding="utf-8"):
            raise ValueError(f"Stale exhibit: {dest}")
    print("Both exhibits match the trial table.")


if __name__ == "__main__":
    main()
