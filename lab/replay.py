"""Resume a closed experiment outbox against the original receiver with fresh simulated credits."""
import argparse
import json
from pathlib import Path
from queue import Queue, Empty
from threading import Event
from time import monotonic, sleep
from uuid import UUID

from lab.resilience import TOPIC, close, connect, database, digest, head, trace


def resume(path, retry_one=False):
    rid = str(UUID(path.stem))
    if not path.is_file() or path.stem != rid:
        raise ValueError("Expected an existing per-trial database")
    db = database(path)
    ready = Event()
    acks = Queue(maxsize=256)

    def ack(client, userdata, msg):
        try:
            row = json.loads(msg.payload)
            if row["run"] == rid and not acks.full():
                acks.put_nowait((row["n"],row["digest"]))
        except (ValueError, KeyError, TypeError):
            return

    client = connect(TOPIC+"ack/"+rid, ack, ready)
    try:
        if not ready.wait(8):
            raise RuntimeError("No MQTT subscription")
        while item := head(db,"fifo"):
            n, urgent, body, tries = item
            sample = json.loads(body)
            if sample != trace(n):
                raise ValueError("Invalid queued sample")
            packet = json.dumps(dict(run=rid,sample=sample))
            for attempt in range(3):
                if not ready.wait(4):
                    continue
                client.publish(TOPIC+"data",packet,qos=1)
                deadline = monotonic()+2
                while monotonic()<deadline:
                    try:
                        reply = acks.get(timeout=max(0,deadline-monotonic()))
                    except Empty:
                        break
                    if reply == (n,digest(sample)):
                        if retry_one:
                            retry_one = False
                            print("deliberately ignored one ACK",n,flush=True)
                            break
                        with db:
                            db.execute("DELETE FROM pending WHERE n=?",(n,))
                        print("confirmed",n,"attempt",attempt+1,flush=True)
                        break
                if not db.execute("SELECT 1 FROM pending WHERE n=?",(n,)).fetchone():
                    break
            else:
                raise RuntimeError("Delivery unconfirmed. Remaining rows preserved.")
            sleep(.25)  # replenished fixture at up to four publishes per second
    finally:
        close(client)
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("outbox",type=Path)
    parser.add_argument("--ignore-first-ack",action="store_true")
    args = parser.parse_args()
    resume(args.outbox,args.ignore_first_ack)
