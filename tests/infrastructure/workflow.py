"""Drive real UMP APIs from a container inside the authorized lab namespace."""

from concurrent.futures import ThreadPoolExecutor
import json
import socket
from statistics import median
import sys
from time import monotonic

from distributed.scenario import completed, create, state
from examples import cognitive_demo as cognitive
from examples.distributed_demo import diamond, register, result, submit, terminal

ORACLE = {"words": 4, "characters": 27, "category": "short"}


def verify(workflow):
    record = terminal(workflow)
    assert record["status"] == "COMPLETED", record["status"]
    assert len(record["attempts"]) == 4
    assert result(record["tasks"]["aggregate"]["artifact"]) == ORACLE


def run():
    register("extractor", "analyzer", "classifier", "aggregator", "echo")
    document = diamond()
    with ThreadPoolExecutor(max_workers=4) as pool:
        accepted = list(pool.map(submit, [document] * 4))
    workflow = document["workflow_id"]
    assert set(accepted) == {workflow}
    verify(workflow)
    print(workflow)


def benchmark():
    def sample(_):
        start = monotonic()
        verify(submit(diamond()))
        return monotonic() - start

    start = monotonic()
    with ThreadPoolExecutor(max_workers=3) as pool:
        durations = list(pool.map(sample, range(9)))
    elapsed = monotonic() - start
    print(json.dumps({"workflows": len(durations), "tasks": 4 * len(durations),
                      "elapsed_s": round(elapsed, 3), "p50_s": round(median(durations), 3),
                      "max_s": round(max(durations), 3), "workflows_per_minute": round(len(durations) * 60 / elapsed, 1)}))


def cognition():
    response = cognitive.client().submit(cognitive.request())
    cognitive.result(response["request_id"])
    print("Cognitive Core completed and verified the synthetic request")


def negative(operation, host, port):
    address = socket.gethostbyname(host)
    try:
        socket.create_connection((address, int(port)), timeout=2).close()
    except (TimeoutError, ConnectionRefusedError):
        print(f"NetworkPolicy blocked {operation}")
    else:
        raise AssertionError("An unauthorized network path was reachable")


COMMANDS = {"run": run, "verify": verify, "benchmark": benchmark, "cognitive": cognition,
            "create": create, "state": state, "completed": completed, "negative": negative}

if __name__ == "__main__":
    COMMANDS[sys.argv[1]](*sys.argv[2:])
