"""Linux-only checks, local temp databases and private network namespace."""
import json
import os
import random
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

from lab import resilience as bench


def crash(root):
    records = []
    for stage in ("pre_insert","pre_commit","post_commit","post_ack","post_delete"):
        for repeat in range(5):
            with tempfile.TemporaryDirectory() as tmp:
                tx, rx = Path(tmp)/"tx", Path(tmp)/"rx"
                packet = {"run":str(uuid4()), "sample":bench.trace(0)}
                db = bench.database(tx)
                bench.outbox(db)
                assert bench.enqueue(db,packet["sample"])
                db.close()
                db = bench.database(rx)
                db.execute("CREATE TABLE receipts(run TEXT,n INTEGER,digest TEXT,epoch REAL,"
                           "body TEXT,copies INTEGER,PRIMARY KEY(run,n))")
                db.close()
                pid = os.fork()
                if pid == 0:
                    def stop(mark):
                        if mark == stage:
                            os.kill(os.getpid(),signal.SIGKILL)
                    db = bench.database(rx)
                    db.set_trace_callback(lambda sql: stop("pre_commit")
                                          if sql.strip().upper()=="COMMIT" else None)
                    stop("pre_insert")
                    ack = bench.receipt(db,packet)
                    stop("post_commit")
                    assert ack["digest"] == bench.digest(packet["sample"])
                    stop("post_ack")
                    sender = bench.database(tx)
                    with sender:
                        sender.execute("DELETE FROM pending WHERE n=0")
                    stop("post_delete")
                    os._exit(1)
                assert os.waitpid(pid,0)[1] == signal.SIGKILL
                db, sender = bench.database(rx), bench.database(tx)
                before = db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0]
                pending = sender.execute("SELECT body FROM pending").fetchall()
                assert before == int(stage not in ("pre_insert","pre_commit"))
                assert len(pending) == int(stage!="post_delete")
                for body, in pending:
                    ack = bench.receipt(db,dict(packet,sample=json.loads(body)))
                    assert ack["digest"] == bench.digest(packet["sample"])
                    with sender:
                        sender.execute("DELETE FROM pending WHERE n=0")
                contents = db.execute("SELECT digest,copies FROM receipts").fetchall()
                assert contents == [(bench.digest(packet["sample"]),before+len(pending))]
                for conn in (sender,db):
                    assert conn.execute("PRAGMA integrity_check").fetchone()==("ok",)
                    conn.close()
                records.append(dict(stage=stage,repeat=repeat,stored_before=before,
                                    replayed=len(pending),copies=contents[0][1]))
    (root/"crash.json").write_text(json.dumps(records))


def network(root):
    if (sys.argv[2]==os.readlink("/proc/self/ns/net")
            or socket.if_nameindex()!=[(1,"lo")]):
        raise RuntimeError("Run only in a fresh unshare -Urn namespace")
    subprocess.run(["ip","link","set","lo","up"],check=True)
    records = []
    with socket.socket(type=socket.SOCK_DGRAM) as receiver, socket.socket(type=socket.SOCK_DGRAM) as sender:
        receiver.bind(("127.0.0.1",0))
        receiver.settimeout(1)
        sender.settimeout(1)
        def echo():
            while True:
                data, peer = receiver.recvfrom(1024)
                t2 = time.time_ns()
                if not data:
                    return
                receiver.sendto(json.dumps([int(data),t2,time.time_ns()]).encode(),peer)
        worker = threading.Thread(target=echo, daemon=True)
        worker.start()
        for block in range(6):
            order = list(range(6))
            random.Random(block).shuffle(order)
            for arm in order:
                for delay in [2,20,60,10]:
                    subprocess.run(["tc","qdisc","replace","dev","lo","root","netem","delay",
                                    f"{delay}ms"],check=True)
                    mono = time.monotonic_ns()
                    t1 = time.time_ns()
                    sender.sendto(str(t1).encode(),receiver.getsockname())
                    response = sender.recv(1024)
                    t4 = time.time_ns()
                    elapsed = time.monotonic_ns()-mono
                    stamp,t2,t3 = json.loads(response)
                    assert stamp==t1
                    valid = t3-t4<=0<=t2-t1 and abs(t4-t1-elapsed)<1000000
                    records.append(dict(block=block,replica=arm,delay_ms=delay,rtt_ns=elapsed,
                                        clock_valid=valid,stamps_ns=[t1,t2,t3,t4],lower_ns=t3-t4,upper_ns=t2-t1))
        sender.sendto(b"",receiver.getsockname())
        worker.join(2)
    (root/"netem.json").write_text(json.dumps(records))


def sample(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().split()
    mem = {line.split(":")[0]:int(line.split()[1])
           for line in Path(f"/proc/{pid}/status").read_text().splitlines()
           if line.startswith(("VmRSS:","VmHWM:","VmSize:"))}
    return dict(time_ns=time.monotonic_ns(),cpu_ticks=int(fields[13])+int(fields[14]),**mem)


def overhead(root):
    records = []
    for block in range(12):
        order = [False,True]
        random.Random(block+20).shuffle(order)
        for enabled in order:
            with tempfile.TemporaryDirectory() as tmp:
                db = bench.database(Path(tmp)/"rx")
                db.execute("CREATE TABLE receipts(run TEXT,n INTEGER,digest TEXT,epoch REAL,"
                           "body TEXT,copies INTEGER,PRIMARY KEY(run,n))")
                run = str(uuid4())
                samples = [sample(os.getpid())]
                start, cpu = time.monotonic_ns(),time.process_time_ns()
                for i in range(800):
                    bench.receipt(db,dict(run=run,sample=bench.trace(i%80)))
                    if enabled and i%10==0:
                        samples.append(sample(os.getpid()))
                duration, used = time.monotonic_ns()-start,time.process_time_ns()-cpu
                samples.append(sample(os.getpid()))
                assert db.execute("SELECT count(*),sum(copies) FROM receipts").fetchone()==(80,800)
                db.close()
                records.append(dict(block=block,enabled=enabled,wall_ns=duration,cpu_ns=used,
                                    samples=samples))
    (root/"cost.json").write_text(json.dumps(records))


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    root = Path(sys.argv[1])
    if len(sys.argv)>2:
        network(root)
    else:
        crash(root)
        overhead(root)
        subprocess.run(["unshare","-Urn",sys.executable,"-m","lab.field_checks",
                        str(root),os.readlink("/proc/self/ns/net")],check=True)

