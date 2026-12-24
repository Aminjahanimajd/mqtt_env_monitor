"""One full-length six-arm smoke block in a disposable Linux network."""
import asyncio
import json
import os
from pathlib import Path
import random
import socket
import subprocess
import sys
import threading

from amqtt.broker import Broker
from lab import campaign, resilience


def arms(root):
    stop, ready = threading.Event(),threading.Event()
    rx = threading.Thread(target=resilience.receive,args=(root,stop),kwargs={"started":ready})
    rx.start()
    try:
        if not ready.wait(12):
            raise RuntimeError("No subscriber")
        order = list(campaign.POLICIES)
        random.Random(901).shuffle(order)
        for policy in order:
            resilience.trial(root,policy,"scarce",1,selector=campaign.choose)
            if not rx.is_alive():
                raise RuntimeError("Lost subscriber")
    finally:
        stop.set()
        rx.join()


async def run(root):
    if sys.argv[2]==os.readlink("/proc/self/ns/net") or socket.if_nameindex()!=[(1,"lo")]:
        raise RuntimeError("Private namespace required")
    root.mkdir()
    subprocess.run(["ip","link","set","lo","up"],check=True)
    subprocess.run(["tc","qdisc","add","dev","lo","root","netem","delay","10ms"],check=True)
    config = {"listeners":{"default":{"type":"tcp","bind":"127.0.0.1:28883"}},
              "plugins":{"amqtt.plugins.authentication.AnonymousAuthPlugin":{"allow_anonymous":True}}}
    broker = Broker(config)
    await broker.start()
    try:
        await asyncio.to_thread(arms,root)
    finally:
        await broker.shutdown()
    (root/"qdisc.txt").write_bytes(subprocess.check_output(["tc","-s","qdisc","show","dev","lo"]))


def launch(root):
    subprocess.run(["unshare","-Urn",sys.executable,"-m","lab.matched_mqtt",str(root),
                    os.readlink("/proc/self/ns/net")],check=True)


if __name__=="__main__":
    if len(sys.argv)==2:
        launch(Path(sys.argv[1]))
    else:
        asyncio.run(run(Path(sys.argv[1])))

