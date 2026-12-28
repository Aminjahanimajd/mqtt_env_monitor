"""Synthetic QoS 1 experiment. Use a dedicated test broker only."""

import argparse
import json
import os
import sqlite3
import time
from pathlib import Path
from threading import Event, Lock
from uuid import UUID

import paho.mqtt.client as mqtt


# Lab ledgers use a single clock domain for issue and confirmation.
# Never compare monotonic timestamps across unrelated hosts or reboots.
clock_ns = time.monotonic_ns if os.getenv("PAIRED_MONOTONIC") == "1" else time.time_ns


class RecorderLease:
    """Short-lived subscription hint. Only a committed receipt retires data."""

    def __init__(self):
        self.until = 0.0

    def refresh(self, now, lifetime=0.55):
        self.until = now + lifetime

    def reset(self):
        self.until = 0.0

    def active(self, now):
        return now < self.until


class RetryWindow:
    """Bound retries per pass and give in-flight confirmations time to arrive."""

    def __init__(self):
        self.defer = {}

    def note(self, seq, now, delay=1.25):
        self.defer[seq] = now + delay

    def due(self, rows, now):
        self.defer = {n: t for n, t in self.defer.items() if t > now}
        return [r for r in rows if r[0] not in self.defer][:16]


def domain():
    if os.getenv("PAIRED_MONOTONIC") != "1":
        return "wall"
    path = Path("/proc/sys/kernel/random/boot_id")
    if not path.is_file():
        raise ValueError("Monotonic ledger requires a Linux boot identifier")
    return "monotonic:" + path.read_text().strip()


class Ledger:
    def __init__(self, path, run, policy, role, wal=False):
        self.db = sqlite3.connect(path, timeout=0.25, check_same_thread=False)
        self.db.execute(
            "PRAGMA journal_mode=WAL" if wal else "PRAGMA journal_mode=DELETE"
        )
        self.db.executescript("""
  PRAGMA synchronous=FULL;
  CREATE TABLE IF NOT EXISTS metadata (id integer primary key, run, policy, role);
  CREATE TABLE IF NOT EXISTS sent (seq integer primary key, born integer, attempts integer default 0, ack integer);
  CREATE INDEX IF NOT EXISTS retry_order ON sent(attempts,seq) WHERE ack IS NULL;
  CREATE TABLE IF NOT EXISTS timing (id integer primary key, domain text NOT NULL);
  CREATE TABLE IF NOT EXISTS received (seq integer primary key, born integer, arrival integer, copies integer default 1);
  """)
        with self.db:
            self.db.execute(
                "insert or ignore into metadata values(1,?,?,?)", (run, policy, role)
            )
            if self.db.execute("select run,policy,role from metadata").fetchone() != (
                run,
                policy,
                role,
            ):
                raise ValueError("use a separate ledger")
            marker = domain()
            seen = self.db.execute("select domain from timing where id=1").fetchone()
            if seen is None:
                if (
                    self.db.execute(
                        "select 1 from sent union all select 1 from received limit 1"
                    ).fetchone()
                    and os.getenv("ALLOW_LEGACY_LEDGER") != "1"
                ):
                    raise ValueError(
                        "Legacy ledger lacks clock metadata. Confirm clock and boot before opt-in."
                    )
                self.db.execute("insert into timing values(1,?)", (marker,))
            elif seen[0] != marker:
                raise ValueError("Clock domain or boot changed. Use a new run.")

    def issue(self):
        with self.db:
            return self.db.execute(
                "insert into sent(born) values(?)", (clock_ns(),)
            ).lastrowid

    def store(self, seq, born):
        with self.db:
            self.db.execute(
                "insert into received(seq,born,arrival) values(?,?,?) on conflict(seq) do update set copies=copies+1",
                (seq, born, clock_ns()),
            )
            if self.db.execute(
                "select born from received where seq=?", (seq,)
            ).fetchone() != (born,):
                raise ValueError("conflicting sequence")

    def confirm(self, seq, born, received=None):
        with self.db:
            self.db.execute(
                "update sent set ack=? where seq=? and born=? and ack is null",
                (clock_ns() if received is None else received, seq, born),
            )

    def pending(self):
        return self.db.execute(
            "select seq,born from sent where ack is null order by attempts,seq limit 64"
        ).fetchall()


def make_client(identity, persistent):
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=identity,
        clean_session=not persistent,
        protocol=mqtt.MQTTv311,
    )
    client.max_queued_messages_set(256)
    client.reconnect_delay_set(min_delay=1, max_delay=1)
    return client


def run(args):
    from queue import Empty, Full, Queue

    confirmations = Queue(512)
    receiver = args.role == "receiver"
    ledger = Ledger(args.db, args.run, args.policy, args.role, args.wal)
    split = args.policy == "split"
    persistent = receiver and args.policy not in ("clean", "split")
    prefix = "delivery/" + args.run + "/" + args.policy + "/"
    dual = split or args.policy == "dual"
    durable = dual or args.policy == "durable"
    store_lock = Lock()
    clients = []
    for port in (
        [args.port, args.backup_port]
        if dual and not (split and receiver)
        else [args.port]
    ):
        clients.append(make_client(prefix + args.role, persistent))
    ready = {c: Event() for c in clients}
    leases = {c: RecorderLease() for c in clients}
    window = RetryWindow()

    def routes():
        return [
            c
            for c in clients
            if ready[c].is_set() and (not durable or leases[c].active(time.monotonic()))
        ]

    def connect(c, u, flags, reason, props):
        if reason.is_failure:
            return
        c.subscribe(prefix + ("data" if receiver else "ack"), qos=1)

    def subscribed(c, u, mid, reasons, props):
        if reasons and not reasons[0].is_failure:
            ready[c].set()

    def message(c, u, msg):
        if msg.retain or len(msg.payload) > 128:
            return
        if not receiver and msg.payload == b"subscribed":
            leases[c].refresh(time.monotonic(), 0.21 if dual else 0.55)
            return
        try:
            seq, born = json.loads(msg.payload)
            if not all(type(v) == int and 0 < v < 2**63 for v in (seq, born)):
                return
            if receiver:
                with store_lock:
                    ledger.store(seq, born)
                c.publish(prefix + "ack", msg.payload, qos=1)
            else:
                confirmations.put_nowait((seq, born, clock_ns()))
        except (ValueError, TypeError, Full, sqlite3.OperationalError) as error:
            print(
                json.dumps({"event": type(error).__name__, "clock_ns": clock_ns()}),
                flush=True,
            )

    def disconnect(c, *_):
        ready[c].clear()
        leases[c].reset()

    def shutdown():
        for c in clients:
            c.disconnect()
        for c in clients:
            c.loop_stop()

    try:
        for c, port in zip(clients, [args.port, getattr(args, "backup_port", None)]):
            c.on_connect = connect
            c.on_subscribe = subscribed
            c.on_disconnect = disconnect
            c.on_message = message
            c.connect_async(args.host, port, keepalive=10)
            c.loop_start()
        deadline = time.monotonic() + 15
        while not any(e.is_set() for e in ready.values()):
            if time.monotonic() >= deadline:
                raise TimeoutError("no subscription")
            time.sleep(0.005)
        print("READY", flush=True)

        def drain():
            for _ in range(512):
                try:
                    ledger.confirm(*confirmations.get_nowait())
                except Empty:
                    break

        def send(seq, born, retry=False):
            available = routes()
            if split and retry:
                available.reverse()
            for c in available:
                result = c.publish(prefix + "data", json.dumps([seq, born]), qos=1)
                if result.rc == mqtt.MQTT_ERR_SUCCESS:
                    break
            else:
                return
            if durable:
                window.note(seq, time.monotonic(), 0.225 if dual else 1.25)
            with ledger.db:
                ledger.db.execute(
                    "update sent set attempts=attempts+1 where seq=?", (seq,)
                )

        if receiver:
            if not durable:
                time.sleep(args.seconds)
                return
            until = time.monotonic() + args.seconds
            while time.monotonic() < until:
                for c in clients:
                    if ready[c].is_set() and not (split and store_lock.locked()):
                        c.publish(prefix + "ack", b"subscribed", qos=0, retain=False)
                time.sleep(
                    min(0.075 if dual else 0.2, max(0, until - time.monotonic()))
                )
            return
        if args.start_monotonic:
            time.sleep(max(0, args.start_monotonic - time.monotonic()))
        elif args.start_utc:
            time.sleep(max(0, args.start_utc - time.time()))
        start = time.monotonic()
        next_retry = start + 0.2
        for i in range(args.count):
            time.sleep(max(0, start + i * args.interval - time.monotonic()))
            drain()
            seq = ledger.issue()
            send(
                seq,
                ledger.db.execute(
                    "select born from sent where seq=?", (seq,)
                ).fetchone()[0],
            )
            if durable and routes() and time.monotonic() >= next_retry:
                for n, b in window.due(ledger.pending(), time.monotonic()):
                    if n != seq:
                        send(n, b, True)
                next_retry = time.monotonic() + (0.07 if dual else 0.2)
        end = time.monotonic() + args.grace
        while time.monotonic() < end:
            drain()
            if durable and routes() and time.monotonic() >= next_retry:
                for row in window.due(ledger.pending(), time.monotonic()):
                    send(*row, retry=True)
                next_retry = time.monotonic() + (0.07 if dual else 0.2)
            time.sleep(0.025)
        shutdown()
        drain()
        print(
            ledger.db.execute(
                "select count(*),count(ack),sum(attempts) from sent"
            ).fetchone()
        )
    finally:
        shutdown()
        ledger.db.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("role", choices=["receiver", "sender"])
    p.add_argument(
        "policy", choices=["clean", "persistent", "durable", "dual", "split"]
    )
    p.add_argument("run", type=lambda x: str(UUID(x)))
    p.add_argument("db", type=Path)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=18883)
    p.add_argument("--seconds", type=int, default=90)
    p.add_argument("--backup-port", type=int, default=19885)
    p.add_argument("--count", type=int, default=200)
    p.add_argument("--interval", type=float, default=0.1)
    p.add_argument("--grace", type=float, default=10)
    p.add_argument("--wal", action="store_true")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--start-utc", type=float, default=0)
    group.add_argument("--start-monotonic", type=float, default=0)
    args = p.parse_args()
    if (
        args.policy in ("dual", "split")
        and args.role == "sender"
        and (args.port == args.backup_port or not 1 <= args.backup_port <= 65535)
    ):
        p.error("choose a distinct backup port")
    if not (
        1 <= args.count <= 100000
        and 0.01 <= args.interval <= 5
        and 0 <= args.grace <= 600
        and 1 <= args.seconds <= 86400
    ):
        p.error("invalid run bounds")
    run(args)


if __name__ == "__main__":
    main()
