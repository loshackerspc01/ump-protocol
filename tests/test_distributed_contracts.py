import unittest
from uuid import uuid4

from services.contracts import ContractError, check
from services.distributed.workflows import dag


class DistributedContractTests(unittest.TestCase):
    def test_topological_order(self):
        root = {"task_id": "root", "capability": "test.root", "payload": {}, "dependencies": {},
                "timeout_seconds": 5, "max_attempts": 1}
        child = root | {"task_id": "child", "dependencies": {"input": "root"}}
        workflow = {"workflow_id": str(uuid4()), "correlation_id": str(uuid4()), "timeout_seconds": 30,
                    "tasks": [child, root]}
        self.assertEqual(list(dag(workflow)), ["root", "child"])
        with self.assertRaises(ContractError):
            dag(workflow | {"tasks": [child]})
        with self.assertRaises(ContractError):
            dag(workflow | {"tasks": [root, root]})

    def test_protocol_versions_are_explicit(self):
        with self.assertRaises(ContractError):
            check("message-envelope", {"protocol_version": "0.1"})
