from datetime import datetime
import json
import unittest
from uuid import uuid4

from examples.distributed_demo import definition, diamond, register, result, runtime, status, submit, task, terminal, wait_for
from services.common import secret
from services.contracts import ContractError, check
from services.distributed.auth import artifacts, call


class DistributedProfileTests(unittest.TestCase):
    def test_diamond_parallel_fan_in_integrity_and_isolation(self):
        register("extractor", "analyzer", "classifier", "aggregator")
        doc = diamond()
        workflow_id = submit(doc)
        self.assertEqual(submit(doc), workflow_id)
        state = terminal(workflow_id)
        self.assertEqual(state["status"], "COMPLETED", state)
        tasks = state["tasks"]
        self.assertEqual(result(tasks["extract"]["artifact"]), {"text": "UMP shares verified results"})
        self.assertEqual(result(tasks["aggregate"]["artifact"]), {"words": 4, "characters": 27, "category": "short"})
        attempt = {row["task_id"]: row for row in state["attempts"]}
        self.assertLessEqual(attempt["extract"]["finished_at"], min(attempt["analyze"]["started_at"], attempt["classify"]["started_at"]))
        start = [datetime.fromisoformat(attempt[name]["started_at"]) for name in ("analyze", "classify")]
        output = [datetime.fromisoformat(tasks[name]["artifact"]["created_at"]) for name in ("analyze", "classify")]
        self.assertLess(max(start), min(output), "Both workers started before either produced an artifact")
        self.assertGreaterEqual(attempt["aggregate"]["started_at"], max(attempt["analyze"]["finished_at"], attempt["classify"]["finished_at"]))
        ref = tasks["aggregate"]["artifact"]
        observer = secret("observer/http")
        self.assertEqual(runtime(f"/workflows/{workflow_id}", token=observer)[0], 404)
        self.assertEqual(call("artifact-store", f"/objects/{ref['artifact_id']}/data", token=observer)[0], 404)
        self.assertEqual(call("artifact-store", f"/objects/{ref['artifact_id']}")[0], 401)
        self.assertEqual(runtime("/workflows", method="POST", body=doc | {"correlation_id": str(uuid4())})[0], 409)
        code, body = runtime("/metrics")
        self.assertEqual(code, 200)
        self.assertIn("pending_messages", json.loads(body))

    def test_reject_incompatible_contracts_cycles_and_absent_auth(self):
        register("extractor", "analyzer", "classifier", "aggregator")
        self.assertEqual(call("runtime", "/distributed/workflows", method="POST", body=diamond())[0], 401)
        cycle = definition([
            task("one", "analyzer", dependencies={"source": "two"}),
            task("two", "analyzer", dependencies={"source": "one"}),
        ])
        self.assertEqual(runtime("/workflows", method="POST", body=cycle)[0], 422)
        invalid = diamond()
        invalid["tasks"][-1]["dependencies"]["analysis"] = "extract"
        self.assertEqual(runtime("/workflows", method="POST", body=invalid)[0], 422)

    def test_retry_timeout_dead_letter_and_cancel(self):
        register("echo")
        retry = submit(definition([task("echo", "echo", payload={"text": "retry-once"})]))
        state = terminal(retry)
        self.assertEqual(state["status"], "COMPLETED", state)
        self.assertEqual([a["status"] for a in state["attempts"]], ["FAILED", "COMPLETED"])
        self.assertNotEqual(state["attempts"][0]["id"], state["attempts"][1]["id"])

        fail = submit(definition([task("echo", "echo", payload={"text": "retry-always"})]))
        state = terminal(fail)
        self.assertEqual(state["tasks"]["echo"]["state"], "DEAD_LETTERED", state)
        self.assertEqual(len(state["attempts"]), 2)

        slow = submit(definition([task("echo", "echo", payload={"text": "slow"}, timeout=2, attempts=1)]))
        state = terminal(slow)
        self.assertEqual(state["attempts"][0]["status"], "TIMED_OUT")
        self.assertEqual(state["tasks"]["echo"]["state"], "DEAD_LETTERED")

        active = submit(definition([task("echo", "echo", payload={"text": "slow"})]))
        wait_for(lambda: status(active)["tasks"]["echo"]["state"] == "RUNNING")
        self.assertEqual(runtime(f"/workflows/{active}/cancel", method="POST")[0], 200)
        state = terminal(active)
        self.assertEqual(state["tasks"]["echo"]["state"], "CANCELLED")
        self.assertEqual(state["attempts"][0]["status"], "CANCELLED")

        cancelled = submit(definition([task("wait", "unregistered", payload={"text": "still waiting"})]))
        wait_for(lambda: status(cancelled)["tasks"]["wait"]["state"] == "WAITING_CAPABILITY")
        self.assertEqual(runtime(f"/workflows/{cancelled}/cancel", method="POST")[0], 200)
        self.assertEqual(terminal(cancelled)["tasks"]["wait"]["state"], "CANCELLED")

    def test_version_specific_schemas_preserve_the_phase_one_binding(self):
        from fixtures import request
        legacy = request()
        check("execution-request", legacy)
        with self.assertRaises(ContractError):
            check("task-command", legacy)
        self.assertEqual(call("runtime", "/executions", method="POST", body=legacy)[0], 200)
