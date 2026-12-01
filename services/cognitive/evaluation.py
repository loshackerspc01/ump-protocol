"""Independent result oracle and bounded reflection."""

from services.contracts import ContractError, check, check_contract
from ump.text import normalize

from .planning import CATALOGUE, FACTORY_CAPABILITY, record_id, signature

TRANSIENT = {"task-timeout", "infrastructure-error", "worker-unavailable"}


def assess(row, state, client):
    plan = row["plan"]
    data, artifacts, actual = {}, {}, {}
    errors = []
    expected_tasks = {task["task_id"]: task for task in plan["workflow"]["tasks"]}
    for task_id, spec in expected_tasks.items():
        task = state["tasks"].get(task_id, {})
        if task.get("state") != "COMPLETED":
            continue
        ref = task["artifact"]
        binding = signature(task["binding"])
        if any(binding.get(key) != value for key, value in row["plan_signature"][task_id].items()):
            errors.append("binding-changed")
        if spec["capability"] == FACTORY_CAPABILITY and not binding.get("image_digest"):
            errors.append("missing-image-pin")
        expected = CATALOGUE[spec["capability"]]["output_schema"]
        if ref["output_schema"] != expected or binding.get("output_schema") != expected:
            errors.append("artifact-schema-mismatch")
            continue
        candidate = client.artifact(ref)
        try:
            check_contract(expected, candidate)
        except ContractError:
            errors.append("artifact-contract-invalid")
            continue
        data[task_id] = candidate
        artifacts[task_id] = ref | {"execution_id": task["execution_id"],
                                    "source_reference": f"urn:ump:artifact:{ref['artifact_id']}"}
        actual[task_id] = binding
    text = normalize({"text": row["document"]["resolved_text"]})["text"]
    words = text.split()
    expected = {"words": len(words), "characters": len(text), "category": "short" if len(words) < 10 else "long"}
    if row["document"]["analysis_depth"] == "detailed":
        expected["mean_word_length_hundredths"] = (100 * sum(map(len, words)) + len(words) // 2) // len(words) if words else 0
    source_matches = all(data.get(task, {}).get("text") == text for task in ("extract", "normalize") if task in expected_tasks)
    matches = (data.get("report") == expected and source_matches and
               data.get("classify") == {"category": expected["category"]} and
               data.get("analyze") == {key: val for key, val in expected.items() if key != "category"})
    checks = {"contracts": not errors and bool(artifacts), "complete": artifacts.keys() == expected_tasks.keys(),
              "correct": matches, "pinned-bindings": not errors and bool(actual)}
    missing = [key for key in expected_tasks if key not in artifacts]
    transient = any((task.get("error") or {}).get("code") in TRANSIENT or
                    (task.get("error") or {}).get("retryable") is True for task in state["tasks"].values())
    if errors or (not missing and not matches):
        result, action = "NON_RETRYABLE_FAILURE", "review"
    elif all(checks.values()):
        result, action = "SUCCESS", "finish"
    elif transient:
        result, action = "RETRYABLE_FAILURE", "replan"
    elif artifacts:
        result, action = "PARTIAL_SUCCESS", "partial"
    else:
        result, action = "INSUFFICIENT_EVIDENCE", "review"
    refs = [record["source_reference"] for record in row["evidence"]] + [ref["source_reference"] for ref in artifacts.values()]
    result_record = {"evaluation_id": record_id(row, f"evaluation:{row['revision']}"),
                     "objective_id": row["objective"]["objective_id"], "workflow_id": state["workflow_id"],
                     "result_status": result, "acceptance_criteria_results": checks, "validation_errors": sorted(set(errors)),
                     "missing_information": missing, "evidence_references": refs[:10],
                     "uncertainty": "none" if result == "SUCCESS" else "bounded", "suggested_next_action": action}
    check("cognitive-evaluation", result_record)
    return result_record, artifacts, actual, data.get("report") if result == "SUCCESS" else None


def can_replan(row, evaluation, remaining):
    return (evaluation["result_status"] == "RETRYABLE_FAILURE" and remaining >= 4
            and row["meter"]["replans"] < row["budget"]["replans"]
            and row["meter"]["workflows"] < row["budget"]["workflows"])


def response(row, report, artifacts):
    summary = None
    if report:
        words, chars, category = (report[key] for key in ("words", "characters", "category"))
        if row["document"]["language"] == "es":
            label = "corto" if category == "short" else "largo"
            summary = f"El documento contiene {words} palabras y {chars} caracteres. La clasificación es {label}."
        else:
            summary = f"The document contains {words} words and {chars} characters. It is classified as {category}."
    return {"summary": summary, "report": report, "artifacts": artifacts, "references": row["evidence"]}
