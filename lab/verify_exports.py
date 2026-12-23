"""Compare Pi A's archived exports with fresh downloads from Pi B via loopback."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from urllib.request import build_opener, ProxyHandler
from uuid import UUID


def verify(root, fetch):
    results = []
    for path in sorted(root.glob("*/manifest.json")):
        rid = str(UUID(json.loads(path.read_bytes())["id"]))
        if rid != path.parent.name:
            raise ValueError(f"Folder name disagrees with manifest for {rid}")
        for fmt in ("json", "csv"):
            archive = path.parent / ("report." + fmt)
            row = dict(run_id=rid, format=fmt, archived="", downloaded="", check="pending")
            try:
                body = archive.read_bytes()
                row["archived"] = hashlib.sha256(body).hexdigest()
                remote = fetch(f"/api/runs/{rid}/export/{fmt}", len(body)+1)
                row["downloaded"] = hashlib.sha256(remote).hexdigest()
                row["check"] = "ok" if body == remote else "different"
            except OSError as exc:
                row["check"] = type(exc).__name__
            results.append(row)
    if not results:
        raise ValueError("No trial manifests found")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--port", type=int, default=38000)
    args = parser.parse_args()
    opener = build_opener(ProxyHandler({}))

    def fetch(path, limit):
        with opener.open(f"http://127.0.0.1:{args.port}{path}", timeout=10) as response:
            return response.read(limit)

    rows = verify(args.root, fetch)
    with (args.root / "verification.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    count = sum(row["check"] == "ok" for row in rows)
    print(f"{count}/{len(rows)} exports identical")
    return 0 if count == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
