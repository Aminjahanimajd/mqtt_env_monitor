"""Build a self-contained HTML report from audited copies of the board logs."""
import json
from pathlib import Path
import argparse
from lab.compare import compare
from lab.maintenance import evaluate, scores
from lab.resilience import trace, N


def build(root):
    trials = compare(root)
    for r in trials:
        records = [json.loads(line) for line in (root/"sender"/(r["run"]+".jsonl")).read_text().splitlines()]
        ack = {}
        for e in records:
            if e["event"] == "ack":
                ack.setdefault(e["n"], e["at"])
        r["samples"] = [dict(t=e["scheduled"],depth=e["depth"],left=e["left"],
                          known=not 14<=e["scheduled"]<15,
                          ack=ack.get(e["n"]),**trace(e["n"]))
                        for e in records if e["event"] == "sample"]
    scenarios = evaluate()
    data = dict(trials=trials, scores=scores(scenarios), scenarios=scenarios)
    raw = json.dumps(data,allow_nan=False,separators=(",",":")).replace("<","\\u003c")
    html = Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    (root/"report.html").write_text(html.replace("/*DATA*/",raw),encoding="utf-8")
    (root/"forecast.json").write_text(json.dumps(data["scores"],indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    build(parser.parse_args().root)
