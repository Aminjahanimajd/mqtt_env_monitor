"""Synthetic QoS 1 experiment. Use a dedicated test broker only."""

import argparse
import json
import os
import sqlite3
import time
from pathlib import Path
from threading import Event
from uuid import UUID

import paho.mqtt.client as mqtt


# Lab ledgers use a single clock domain for issue and confirmation.
# Never compare monotonic timestamps across unrelated hosts or reboots.
clock_ns = time.monotonic_ns if os.getenv("PAIRED_MONOTONIC") == "1" else time.time_ns


class RecorderLease:
    """Short-lived subscription hint. Only a committed receipt retires data."""

    def __init__(self):
        self.until = 0.0

    def refresh(self, now):
        self.until = now + 0.55

    def reset(self):
        self.until = 0.0

    def active(self, now):
        return now < self.until


class RetryWindow:
    """Bound retries per pass and give in-flight confirmations time to arrive."""

    def __init__(self):
        self.defer = {}

    def note(self, seq, now):
        self.defer[seq] = now + 1.25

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


def run(args):
    from queue import Empty, Full, Queue

    confirmations = Queue(512)
    receiver = args.role == "receiver"
    ledger = Ledger(args.db, args.run, args.policy, args.role, args.wal)
    persistent = receiver and args.policy != "clean"
    prefix = "delivery/" + args.run + "/" + args.policy + "/"
    ready = Event()
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=prefix + args.role,
        clean_session=not persistent,
        protocol=mqtt.MQTTv311,
    )
    client.max_queued_messages_set(256)
    client.reconnect_delay_set(min_delay=1, max_delay=1)
    window = RetryWindow()
    lease = RecorderLease()

    def connect(c, u, flags, reason, props):
        if reason.is_failure:
            return
        c.subscribe(prefix + ("data" if receiver else "ack"), qos=1)

    def subscribed(c, u, mid, reasons, props):
        if reasons and not reasons[0].is_failure:
            ready.set()

    def message(c, u, msg):
        if msg.retain or len(msg.payload) > 128:
            return
        if not receiver and msg.payload == b"subscribed":
            lease.refresh(time.monotonic())
            return
        try:
            seq, born = json.loads(msg.payload)
            if not all(type(v) == int and 0 < v < 2**63 for v in (seq, born)):
                return
            if receiver:
                ledger.store(seq, born)
                c.publish(prefix + "ack", msg.payload, qos=1)
            else:
                confirmations.put_nowait((seq, born, clock_ns()))
        except (ValueError, TypeError, Full, sqlite3.OperationalError) as error:
            print(
                json.dumps({"event": type(error).__name__, "clock_ns": clock_ns()}),
                flush=True,
            )

    client.on_connect = connect
    client.on_subscribe = subscribed

    def disconnect(*_):
        ready.clear()
        lease.reset()

    client.on_disconnect = disconnect
    client.on_message = message
    client.connect_async(args.host, args.port, keepalive=10)
    client.loop_start()
    try:
        if not ready.wait(15):
            raise TimeoutError("no subscription")
        print("READY", flush=True)

        def drain():
            for _ in range(512):
                try:
                    ledger.confirm(*confirmations.get_nowait())
                except Empty:
                    break

        def send(seq, born):
            if not ready.is_set() or (
                args.policy == "durable" and not lease.active(time.monotonic())
            ):
                return
            result = client.publish(prefix + "data", json.dumps([seq, born]), qos=1)
            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                print(
                    json.dumps({"event": "publish_deferred", "code": int(result.rc)}),
                    flush=True,
                )
                return
            if args.policy == "durable":
                window.note(seq, time.monotonic())
            with ledger.db:
                ledger.db.execute(
                    "update sent set attempts=attempts+1 where seq=?", (seq,)
                )

        if receiver:
            if args.policy != "durable":
                time.sleep(args.seconds)
                return
            until = time.monotonic() + args.seconds
            while time.monotonic() < until:
                if ready.is_set():
                    client.publish(prefix + "ack", b"subscribed", qos=0, retain=False)
                time.sleep(min(0.2, max(0, until - time.monotonic())))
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
            if (
                args.policy == "durable"
                and ready.is_set()
                and lease.active(time.monotonic())
                and time.monotonic() >= next_retry
            ):
                for n, b in window.due(ledger.pending(), time.monotonic()):
                    if n != seq:
                        send(n, b)
                next_retry = time.monotonic() + 0.2
        end = time.monotonic() + args.grace
        while time.monotonic() < end:
            drain()
            if (
                args.policy == "durable"
                and ready.is_set()
                and lease.active(time.monotonic())
                and time.monotonic() >= next_retry
            ):
                for row in window.due(ledger.pending(), time.monotonic()):
                    send(*row)
                next_retry = time.monotonic() + 0.2
            time.sleep(0.025)
        client.disconnect()
        client.loop_stop()
        drain()
        print(
            ledger.db.execute(
                "select count(*),count(ack),sum(attempts) from sent"
            ).fetchone()
        )
    finally:
        client.disconnect()
        client.loop_stop()
        ledger.db.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("role", choices=["receiver", "sender"])
    p.add_argument("policy", choices=["clean", "persistent", "durable"])
    p.add_argument("run", type=lambda x: str(UUID(x)))
    p.add_argument("db", type=Path)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=18883)
    p.add_argument("--seconds", type=int, default=90)
    p.add_argument("--count", type=int, default=200)
    p.add_argument("--interval", type=float, default=0.1)
    p.add_argument("--grace", type=float, default=10)
    p.add_argument("--wal", action="store_true")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--start-utc", type=float, default=0)
    group.add_argument("--start-monotonic", type=float, default=0)
    args = p.parse_args()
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
