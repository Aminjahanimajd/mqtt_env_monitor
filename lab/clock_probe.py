"""Estimate a remote monotonic clock difference over two established SSH links."""

import argparse
import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor


def interval(samples):
    if not samples or any(r < l for l, _, r in samples):
        raise ValueError("invalid probe")
    lower = max(remote - right for _, remote, right in samples)
    upper = min(remote - left for left, remote, _ in samples)
    if lower > upper:
        raise ValueError("inconsistent clock samples")
    return lower, upper


def estimate(a, b):
    low_a, high_a = interval(a)
    low_b, high_b = interval(b)
    return low_b - high_a, high_b - low_a


def sample(host):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.@-]*", host):
        raise ValueError("invalid SSH alias")
    out = []
    for _ in range(8):
        left = time.monotonic()
        stamp = float(
            subprocess.check_output(
                [
                    "ssh",
                    "-oBatchMode=yes",
                    "-oStrictHostKeyChecking=yes",
                    host,
                    "python3 -S -c 'import time;print(time.monotonic())'",
                ],
                timeout=10,
            )
        )
        out.append((left, stamp, time.monotonic()))
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("sender")
    p.add_argument("receiver")
    args = p.parse_args()
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(sample, [args.sender, args.receiver])
    low, high = estimate(a, b)
    print(
        json.dumps(
            dict(lower=low, upper=high, offset=(low + high) / 2, width=high - low)
        )
    )
    if high - low > 0.18:
        raise SystemExit(
            "Clock interval too wide. Use SSH connection multiplexing and repeat."
        )
