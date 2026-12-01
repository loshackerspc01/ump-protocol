from datetime import timedelta
import unittest
from uuid import uuid4

from services.cognitive import evaluation, knowledge, planning, providers, store
from services.contracts import ContractError
from services.distributed.wire import now


def row(depth="standard"):
    data = {"id": uuid4(), "session_id": uuid4(), "correlation_id": uuid4(), "deadline": now() + timedelta(seconds=100),
            "revision": 0, "budget": store.BUDGET.copy(), "meter": store.METER.copy(),
            "document": {"analysis_depth": depth, "resolved_text": "A short document", "language": "en"}, "evidence": []}
    data["objective"] = planning.make_objective(data)
    return data


def proposed(data):
    depth = data["document"]["analysis_depth"]
    pins = {task: planning.CATALOGUE[capability] if capability != planning.FACTORY_CAPABILITY else None
            for task, capability, _ in planning.topology(depth)}
    return planning.propose(data, pins), pins


class CognitivePolicy(unittest.TestCase):
    def test_intent_corpus(self):
        corpus = [
            ("Analiza el documento y prepara un informe", "analyze_document"),
            ("Extract relevant data from the document", "analyze_document"),
            ("Clasifica los contenidos", "analyze_document"),
            ("Genera estadísticas", "analyze_document"),
            ("Summarize this, please", "analyze_document"),
            ("Hazlo mejor", "clarify"),
            ("Hola", "clarify"),
            ("Ejecuta una orden administrativa", "clarify"),
        ]
        for prompt, expected in corpus:
            with self.subTest(prompt=prompt):
                self.assertEqual(providers.intent_for(prompt), expected)
        print(f"Level A intent corpus: {len(corpus)}/{len(corpus)} correct", flush=True)

    def test_provider_fallback_and_privacy(self):
        router = providers.Router([providers.Deterministic()])
        self.assertEqual(router.pick("ollama", "private", allow_fallback=True).name, "deterministic")
        with self.assertRaisesRegex(providers.ProviderError, "provider-privacy"):
            router.pick("external", "private", allow_fallback=True)
        with self.assertRaisesRegex(providers.ProviderError, "provider-unavailable"):
            router.pick("ollama", "private", allow_fallback=False)
        with self.assertRaisesRegex(providers.ProviderError, "provider-operation-unsupported"):
            router.pick("ollama", "private", allow_fallback=True, operation=providers.Operation.TOOLS)

    def test_invalid_provider_result_and_usage(self):
        for output in ('{"intent": "deploy"}', '{"intent":"clarify","permissions":["network"]}', '{"intent":'):
            with self.assertRaisesRegex(providers.ProviderError, "model-malformed"):
                providers.parse(output, "unit", "m", "1", (2, 2), 0, 100, 100)
        with self.assertRaisesRegex(providers.ProviderError, "usage"):
            providers.parse('{"intent":"clarify"}', "unit", "m", "1", (101, 2), 0, 100, 100)

    def test_contracts_dag_and_permissions(self):
        data = row()
        plan, pins = proposed(data)
        self.assertEqual(len(planning.validate(plan, pins, "standard", provision=False)), 4)
        self.assertEqual(data["objective"]["children"][2]["dependencies"], [data["objective"]["children"][1]["objective_id"]])
        for change in ("cycle", "schema", "permission", "task-budget"):
            with self.subTest(change=change), self.assertRaises(ContractError):
                plan, pins = proposed(data)
                if change == "cycle":
                    plan["workflow"]["tasks"][0]["dependencies"] = {"source": "report"}
                elif change == "schema":
                    pins["classify"] = pins["classify"] | {"output_schema": "untrusted"}
                elif change == "permission":
                    plan["required_permissions"] = ["network"]
                else:
                    plan["resource_budget"] = plan["resource_budget"] | {"tasks": 2}
                planning.validate(plan, pins, "standard", provision=False)

    def test_missing_capability_requires_opt_in(self):
        plan, pins = proposed(row("detailed"))
        with self.assertRaisesRegex(planning.PlanRejected, "capability-unavailable"):
            planning.validate(plan, pins, "detailed", provision=False)
        selected = planning.validate(plan, pins, "detailed", provision=True)
        self.assertNotIn("service_id", selected["analyze"])

    def test_incomplete_evidence_and_replan_limit(self):
        data = row()
        data["plan"], data["plan_signature"] = proposed(data)
        status = {"workflow_id": data["plan"]["workflow"]["workflow_id"],
                  "tasks": {"analyze": {"state": "FAILED", "error": {"code": "task-timeout"}}}}
        result, artifacts, _, report = evaluation.assess(data, status, None)
        self.assertFalse(artifacts)
        self.assertIsNone(report)
        self.assertEqual(result["result_status"], "RETRYABLE_FAILURE")
        self.assertEqual(len(result["missing_information"]), 4)
        self.assertTrue(evaluation.can_replan(data, result, 30))
        data["meter"]["replans"] = data["budget"]["replans"]
        self.assertFalse(evaluation.can_replan(data, result, 30))
        data["meter"]["replans"] = 0
        self.assertFalse(evaluation.can_replan(data, result, 3))

    def test_local_lexical_embeddings(self):
        model = knowledge.FeatureHash()
        es = model.embed("estadísticas informe análisis")
        en = model.embed("statistics report analysis")
        self.assertEqual(es, en)
        self.assertAlmostEqual(sum(value * value for value in es), 1)
        text = "palabra " * 110
        self.assertEqual("".join(knowledge.split(text)), text)
        self.assertTrue(all(len(item) <= 480 for item in knowledge.split(text)))
