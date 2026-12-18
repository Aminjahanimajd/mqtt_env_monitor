"""Offline reconciliation. No broker, credentials or synchronized clocks needed."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
from statistics import median


def reconcile(events, evidence):
    accepted = {(e["stream"], e["sequence"]) for e in events if e["event"] == "accepted"}
    receipts = Counter((r["stream_id"], r["sequence"]) for r in evidence if r["kind"] == "mqtt")
    missing = sorted(accepted - receipts.keys())
    matched = len(accepted) - len(missing)
    return dict(accepted=len(accepted), matched=matched,
                matched_pct=round(100*matched/len(accepted), 3) if accepted else None,
                missing=len(missing), missing_ids=missing,
                duplicate_receipts=sum(n-1 for key, n in receipts.items() if key in accepted),
                unexpected_receipts=sum(n for key, n in receipts.items() if key not in accepted),
                skipped=sum(e["event"] == "skipped" for e in events),
                late=sum(e["event"] == "late" for e in events),
                rejected=sum(e["event"] == "rejected" for e in events))


def recovery(events, evidence):
    # The marker is recorded on B before A starts reconnecting. The marker RPC
    # brackets the offset from that marker to the start of the reconnect.
    before = [e["seconds"] for e in events if e["event"] == "before_marker"]
    restore = [e["seconds"] for e in events if e["event"] == "restore"]
    marks = [r["elapsed_s"] for r in evidence if r["kind"] == "marker"]
    if len(before) != 1 or len(restore) != 1 or len(marks) != 1:
        return None, None
    fresh = {(e["stream"], e["sequence"]) for e in events
             if e["event"] == "accepted" and e["seconds"] >= restore[0]}
    arrivals = [r["received_elapsed_s"] for r in evidence
                if r["kind"] == "mqtt" and (r["stream_id"], r["sequence"]) in fresh]
    if not arrivals or restore[0] < before[0]:
        return None, None
    delta = min(arrivals) - marks[0]
    # Account for the recorder's millisecond marker rounding.
    return round(max(0, delta - (restore[0]-before[0]) - .001), 4), round(delta + .001, 4)


def resources(probes):
    memory = [r["recorder_memory_bytes"] for r in probes if r.get("recorder_memory_bytes") is not None]
    cpu = [(r["elapsed_s"], r["recorder_cpu_usec"]) for r in probes if r.get("recorder_cpu_usec") is not None]
    percent = None
    if len(cpu) >= 2 and cpu[-1][0] > cpu[0][0] and all(a[1] <= b[1] for a, b in zip(cpu, cpu[1:])):
        percent = round((cpu[-1][1]-cpu[0][1]) / (cpu[-1][0]-cpu[0][0]) / 10000, 3)
    return dict(cpu_one_core_pct=percent, peak_mib=round(max(memory)/2**20, 2) if memory else None)


def inspect_run(folder):
    meta = json.loads((folder/"manifest.json").read_bytes())
    report = json.loads((folder/"report.json").read_bytes())
    events = [json.loads(line) for line in (folder/"sender.jsonl").read_bytes().splitlines()]
    rid = meta["id"]
    if not events or folder.name != rid or report["id"] != rid or any(
            e["id"] != rid or e["stream"] != meta["stream"] for e in events):
        raise ValueError("Mixed or missing run IDs")
    if any(report["recipe"].get(k) != v for k,v in meta["recipe"].items()):
        raise ValueError("Recipe mismatch")
    evidence = report["evidence"]
    with (folder/"report.csv").open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    for raw, data in zip(rows, evidence, strict=True):
        if raw["run_id"] != rid or any(raw[k] != ("" if v is None else str(v)) for k,v in data.items()):
            raise ValueError("CSV/JSON disagreement")
    case = meta["case"]
    duration = meta["recipe"]["duration"]
    planned = list(range(1, duration-2))
    probes = [p for p in evidence if p["kind"] == "probe"]
    reads = [e for e in events if e["event"] == "read"]
    failed_reads = [e for e in reads if e["status"] == 503]
    service = [p for p in probes if p["http_status"] == 503]
    low = [p for p in probes if p["outcome"] == "low_reserve"]
    buffered = [p for p in probes if p["observation_path"] == "local_buffer"]
    delays = [p["response_ms"] for p in probes if p["http_status"] is not None]
    result = reconcile(events, evidence)
    start = next(e["anchor"] for e in events if e["event"] == "start")
    observed = {"link":[e["seconds"]-start for e in failed_reads],
                "telemetry":[e["seconds"]-start for e in events if e["event"] in ("pause","restore")],
                "service":[p["request_elapsed_s"] for p in service],
                "reserve":[p["request_elapsed_s"] for p in low]}.get(case, [])
    lower, upper = recovery(events, evidence)
    evidence_events = [e for e in events if e["event"] in ("accepted","rejected","late","skipped")]
    alert = []
    middle = list(range(duration//3, 2*duration//3))
    for label, series, index in (("link", failed_reads, "tick"), ("link", buffered, "scheduled_s"),
                                 ("service", service, "scheduled_s"), ("reserve", low, "scheduled_s"),
                                 ("telemetry", [e for e in events if e["event"] == "skipped"], "tick")):
        if [item[index] for item in series] != (middle if case == label else []):
            alert.append("unexpected "+label+" window ("+index+")")
    if any(p["broker"] != "connected" or
           (p["http_status"], p["stored_keys"], p["outcome"]) != (
               (503, None, "service_error") if p in service else
               (200, 4, "low_reserve") if p in low else (200, 42, "available"))
           for p in probes):
        alert.append("unexpected probe content")
    attempts = [(e["tick"], e["sequence"]) for e in events if e["event"] == "attempt"]
    outcomes = [(e["tick"], e["sequence"]) for e in evidence_events if e["event"] in ("accepted","rejected")]
    if attempts != outcomes or [n for _, n in attempts] != list(range(1, len(attempts)+1)):
        alert.append("attempt mismatch")
    transitions = [e["event"] for e in events if e["event"] in ("connect","disconnect","pause","restore")]
    expected = ["connect","disconnect"]
    if case == "telemetry":
        expected = ["connect","pause","disconnect","restore","connect","disconnect"]
    if transitions != expected or any(not e["success"] for e in events if e["event"] == "connect"):
        alert.append("connection transitions")
    middle_ids = {(e["stream"],e["sequence"]) for e in events
                  if e["event"] == "accepted" and e["tick"] in middle}
    during = {key for r in evidence if r["kind"] == "mqtt"
              and (key := (r["stream_id"],r["sequence"])) in middle_ids
              and duration//3 <= r["received_elapsed_s"] < 2*duration//3}
    if report["state"] != "completed" or not any(e["event"] == "end" for e in events):
        alert.append("incomplete")
    if [e["tick"] for e in evidence_events] != planned or [e["tick"] for e in reads] != planned:
        alert.append("tick coverage")
    if [p["scheduled_s"] for p in probes] != list(range(duration)) or report["summary"]["unknown_probes"]:
        alert.append("probe coverage")
    if any(result[k] for k in ("late","missing","rejected","duplicate_receipts","unexpected_receipts")):
        alert.append("delivery anomaly")
    if not result["accepted"] or report["summary"]["local_mqtt_overflow"]:
        alert.append("check MQTT capture")
    if any(e["status"] not in (200,503) for e in reads):
        alert.append("control errors")
    if during != middle_ids:
        alert.append("middle-window arrival")
    if case == "telemetry" and (lower is None or len(observed) != 2):
        alert.append("recovery unavailable")
    return dict(id=rid, case=case, repeat=meta["repeat"], duration_s=duration,
                check=", ".join(alert) or "ok", planned=len(planned), **result,
                middle_matched=len(during), probes=len(probes), read_503=len(failed_reads), buffered=len(buffered),
                status_503=len(service), low=len(low),
                first_event_s=round(observed[0],4) if observed else None,
                last_event_s=round(observed[-1],4) if observed else None,
                recovery_min_s=lower, recovery_max_s=upper,
                http_median_ms=median(delays) if delays else None, **resources(probes))


def summarize(root, matrix=False):
    results = []
    groups = defaultdict(list)
    problems = []
    for path in sorted(root.glob("*/manifest.json")):
        try:
            row = inspect_run(path.parent)
            meta = json.loads(path.read_bytes())
            key = tuple(meta[k] for k in ("environment","transport","version","runner_sha256"))
        except (ValueError, KeyError, OSError, StopIteration, TypeError, csv.Error) as error:
            problems.append(f"{path.parent.name} incomplete or inconsistent: {error}")
            continue
        results.append(row)
        groups[(*key,row["duration_s"],row["case"])].append(row)
        if row["check"] != "ok":
            problems.append(row["id"]+" "+row["check"])
    if matrix:
        expected = Counter((case, i, 48) for case in ("normal","telemetry","reserve","service","link")
                           for i in range(1,4))
        actual = Counter((r["case"],r["repeat"],r["duration_s"]) for r in results)
        if actual != expected or len({k[:4] for k in groups}) != 1:
            problems.append("Expected three 48 s repeats per case in one environment and version")
    if results:
        with (root/"runs.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=results[0])
            writer.writeheader()
            writer.writerows(sorted(results, key=lambda x:(x["case"],x["repeat"])))
    lines = ["# Synthetic telemetry and simulated QKD status", "",
             "Cells show the median [minimum, maximum] across recorded runs. Check runs.csv for deviations.",
             "Recovery bounds cover reconnect initiation through first fresh MQTT receipt. CPU is % of one core.", ""]
    for key, group in sorted(groups.items()):
        env, transport, version, digest, duration, case = key
        lines += [f"## {case} · {len(group)} × {duration} s", "",
                  f"{env} · {transport} · {version} · runner {digest[:12]}", "",
                  "| Metric | Median [min, max] | Available runs |","|---|---|---|"]
        for field in group[0]:
            if field in ("id","case","repeat","duration_s","missing_ids","check"):
                continue
            values = [r[field] for r in group if r[field] is not None]
            value = f"{median(values):.4g} [{min(values):.4g}, {max(values):.4g}]" if values else "—"
            lines.append(f"| {field} | {value} | {len(values)} |")
        lines.append("")
    if not results:
        (root/"runs.csv").unlink(missing_ok=True)
        problems.append("No complete runs")
    if problems:
        lines += ["## Review required", "", *problems]
    (root/"summary.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    print(f"{len(results)} analyzed. {len(problems)} to review.", *problems, sep="\n")
    return not problems


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--matrix", action="store_true", help="Require the full 5 × 3 design")
    args = parser.parse_args()
    raise SystemExit(0 if summarize(args.root, args.matrix) else 1)
