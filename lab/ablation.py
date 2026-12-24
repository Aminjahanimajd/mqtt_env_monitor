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


def factorial_design(seed):
    from lab.campaign import POLICIES
    rng = random.Random(seed)
    orders = []
    for _ in range(2):
        base = rng.sample(POLICIES,len(POLICIES))
        orders.extend([base[i:]+base[:i] for i in range(len(base))])
    rng.shuffle(orders)
    return orders


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("sender", "receiver"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--factorial", action="store_true", help="Six policies with ACK timing")
    parser.add_argument("--seed",type=int,default=SEED)
    args = parser.parse_args()
    args.root.mkdir()
    selector = None
    files = [Path(__file__),Path(bench.__file__)]
    orders = design(args.seed)
    if args.factorial:
        from lab import campaign
        files.append(Path(campaign.__file__))
        selector = campaign.choose
        orders = factorial_design(args.seed)
    if args.smoke:
        orders = [("priority",)]
    topic = PREFIX + ("smoke/" if args.smoke else "study/")
    if args.factorial:
        topic += "factorial/"
    sources = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
               for p in files}
    manifest = dict(seed=args.seed, orders=orders, topic=topic, sources=sources,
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
                    if selector:
                        bench.trial(args.root,policy,"scarce",index,topic,selector,timing=True)
                    else:
                        bench.trial(args.root, policy, "scarce", index, topic)
        if not monitor.is_alive() and not stop.is_set():
            raise RuntimeError("Resource sampler stopped")
    finally:
        stop.set()
        monitor.join(3)


if __name__ == "__main__":
    main()
