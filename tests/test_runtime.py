import unittest
from ump import Manifest, Runtime, Task, Ref, UMPError


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        def provision(cap):
            self.calls.append(cap)
            if cap == "count":
                return Manifest("counter", "1", cap, {"text": str}, {"n": int}), lambda d: {"n": len(d["text"])}
        self.r = Runtime(provision)
        self.r.register(Manifest("normalizer", "1", "norm", {"text": str}, {"text": str}), lambda d: {"text": d["text"].strip()})

    def test_chain_and_reuse(self):
        tasks = [Task("b", "count", {"text": Ref("a", "text")}), Task("a", "norm", {"text": " hi "})]
        for _ in range(2):
            output = self.r.run(tasks)
            self.assertEqual(self.r.artifacts[output["b"]], {"n": 2})
        self.assertEqual(self.calls, ["count"])
        self.assertEqual(len(self.r.events), 4)
        self.assertEqual(self.r.events[0]["workflow_id"], self.r.events[1]["workflow_id"])
        self.assertNotEqual(self.r.events[0]["workflow_id"], self.r.events[2]["workflow_id"])

    def test_cycle(self):
        with self.assertRaises(UMPError):
            self.r.run([Task("a", "norm", {"text": Ref("a", "text")})])
        self.assertEqual(self.r.events, [])

    def test_missing_dependency(self):
        with self.assertRaises(UMPError):
            self.r.run([Task("a", "norm", {"text": Ref("b", "text")})])

    def test_schema_mismatch(self):
        with self.assertRaises(UMPError):
            self.r.run([Task("a", "norm", {"text": 1})])

    def test_incompatible_reference(self):
        with self.assertRaises(UMPError):
            self.r.run([Task("a", "count", {"text": "x"}), Task("b", "norm", {"text": Ref("a", "n")})])
        self.assertEqual(self.r.events, [])

    def test_invalid_output(self):
        self.r.register(Manifest("bad", "1", "bad", {}, {"n": int}), lambda d: {"n": True})
        with self.assertRaises(UMPError):
            self.r.run([Task("a", "bad", {})])
        self.assertEqual(self.r.events, [])

    def test_duplicate_capability(self):
        with self.assertRaises(UMPError):
            self.r.register(Manifest("other", "1", "norm", {}, {}), lambda d: {})

    def test_unknown_capability(self):
        with self.assertRaises(UMPError):
            self.r.run([Task("a", "unknown", {})])


if __name__ == "__main__":
    unittest.main()
