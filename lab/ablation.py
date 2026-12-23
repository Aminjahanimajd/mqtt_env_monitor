"""Balanced two-board scheduling study. Always use new directories."""
import argparse
import hashlib
import itertools
import json
import platform
import random
import signal
import time
from pathlib import Path
from threading import Event, Thread

from lab import resilience as bench

ARMS = ("fifo", "priority", "adaptive")
SEED = 20261223
PREFIX = "phoqus/ablation/v1/"


def design(seed=SEED):
    orders = list(itertools.permutations(ARMS)) * 2
    random.Random(seed).shuffle(orders)
    return orders


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("sender", "receiver"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    args.root.mkdir()
    orders = [("priority",)] if args.smoke else design()
    topic = PREFIX + ("smoke/" if args.smoke else "study/")
    sources = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
               for p in (Path(__file__), Path(bench.__file__))}
    manifest = dict(seed=SEED, orders=orders, topic=topic, sources=sources,
                    python=platform.python_version(), os=platform.system(),
                    kernel=platform.release(), arch=platform.machine(),
                    cooldown_s=2, sample_period_s=bench.PERIOD, alarm_deadline_s=2)
    (args.root/"design.json").write_text(json.dumps(manifest, indent=2))
    stop = Event()
    monitor = Thread(target=bench.resources, args=(args.root, stop), daemon=True)
    monitor.start()
    try:
        if args.role == "receiver":
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
            bench.receive(args.root, stop, topic)
        else:
            for index, order in enumerate(orders, 1):
                for policy in order:
                    time.sleep(2)
                    if not monitor.is_alive():
                        raise RuntimeError("Resource sampler stopped")
                    bench.trial(args.root, policy, "scarce", index, topic)
        if not monitor.is_alive() and not stop.is_set():
            raise RuntimeError("Resource sampler stopped")
    finally:
        stop.set()
        monitor.join(3)


if __name__ == "__main__":
    main()
