"""Independent SeQUeNCe BB84 simulation. Export counts and timing only."""
from pathlib import Path
import json
import sys

from sequence.kernel.timeline import Timeline
from sequence.topology.node import QKDNode
from sequence.components.optical_channel import QuantumChannel, ClassicalChannel
from sequence.qkd.BB84 import pair_bb84_protocols


def link(km,seed):
    duration = 2*10**9
    timeline = Timeline(duration)
    timeline.seed(seed)
    a = QKDNode("alice",timeline,stack_size=1,seed=seed)
    b = QKDNode("bob",timeline,stack_size=1,seed=seed+1)
    a.destination = b.name
    b.destination = a.name
    for sender,receiver in ((a,b),(b,a)):
        ClassicalChannel("cc"+sender.name,timeline,distance=km*1000).set_ends(sender,receiver.name)
        QuantumChannel("fiber"+sender.name,timeline,attenuation=.0002,
                       distance=km*1000).set_ends(sender,receiver.name)
    src, dst = a.protocol_stack[0], b.protocol_stack[0]
    pair_bb84_protocols(src,dst)
    timeline.init()
    src.push(256,8)
    timeline.run()
    return dict(km=km,seed=seed,window_ps=duration,target_blocks=8,block_bits=256,
                delivered=len(src.error_rates),first_block_s=src.latency or None,
                disagreement_fractions=[float(x) for x in src.error_rates])


if __name__=="__main__":
    with Path(sys.argv[1]).open("x") as stream:
        for seed in range(10,30,2):
            for distance in (5,15,40):
                print(json.dumps(link(distance,seed)),file=stream,flush=True)

