"""Regenerate the path comparison directly from published aggregate rows."""

import csv
from pathlib import Path
from .paired import faults

docs = Path(__file__).resolve().parents[1] / "docs"


def table(campaign, channels):
    with (docs / f"{campaign}-summary.csv").open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != 105:
        raise ValueError("Incomplete campaign")
    output = [
        "| Fault | Channel | Stored | Confirmed | Within 500 ms | Per-block range | Extra arrivals |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for fault in [*faults, "All"]:
        for ch in channels:
            selected = [
                r
                for r in rows
                if r["policy"] == ch and (fault == "All" or r["fault"] == fault)
            ]
            expected = {
                (f, str(b))
                for f in (faults if fault == "All" else [fault])
                for b in range(5)
            }
            if {(r["fault"], r["block"]) for r in selected} != expected or len(
                selected
            ) != len(expected):
                raise ValueError("Missing or repeated block")

            def total(key):
                return sum(int(r[key]) for r in selected)

            counts = [
                sum(int(r["within_500ms"]) for r in selected if int(r["block"]) == b)
                for b in range(5)
            ]
            if total("issued") != len(selected) * 24:
                raise ValueError("Incorrect denominator")
            output.append(
                f"| {fault} | {ch} | {total('stored')} | {total('confirmed')} | {sum(counts)} | {min(counts)}–{max(counts)} | {total('extra_arrivals')} |"
            )
    return "\n".join(output)


def render():
    return (
        """# Confirmation deadlines under failure

Each row covers 120 issued readings across five blocks of 24. Totals cover 840 per channel. Per-block range is the minimum and maximum number confirmed within 500 ms in a block, out of 24 per condition or 168 overall. These are counts, not confidence intervals. Extra arrivals include repeated successful writes before deduplication. No network byte counts were collected.

## Two Pi 4 boards, two broker paths

"""
        + table("dual", ["persistent", "durable", "dual"])
        + """

## One Pi 4, local sockets and two recorder processes

"""
        + table("split", ["durable", "dual", "split"])
        + """

## Distributed split trial, two Pi 4 boards with both recorders on the receiving board

"""
        + table("distributed", ["durable", "dual", "split"])
        + """

Compare channels within a table. The separate runs used different network paths and resource contention. Read the [experiment design](path-study.md) before interpreting the results.
"""
    )


if __name__ == "__main__":
    print(render(), end="")
