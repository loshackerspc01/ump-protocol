"""Read-only extension ports for an Adaptive Runtime implementation."""

from typing import Mapping, Protocol, Sequence, TypedDict


class Experience(TypedDict):
    procedure_digest: str
    workflow_id: str
    objective_id: str
    criteria: Mapping[str, bool]
    meter: Mapping[str, int]


class Recommendation(TypedDict):
    subject: str
    explanation: str
    evidence: Sequence[str]


class ExperienceAnalyzer(Protocol):
    def analyze_experience(self, records: Sequence[Experience]) -> Sequence[Recommendation]: ...


class WorkflowOptimizer(Protocol):
    def propose_workflow(self, workflow: Mapping, evidence: Sequence[Experience]) -> Recommendation: ...


class ProcedureEvaluator(Protocol):
    def evaluate_procedure(self, digest: str, records: Sequence[Experience]) -> Recommendation: ...


class CapabilityPerformanceAnalyzer(Protocol):
    def assess_capability(self, identity: str, records: Sequence[Experience]) -> Recommendation: ...


class CostOptimizer(Protocol):
    def propose_cost_change(self, budget: Mapping[str, int], records: Sequence[Experience]) -> Recommendation: ...


class AdaptiveScheduler(Protocol):
    def recommend_schedule(self, workload: Sequence[Mapping]) -> Sequence[Recommendation]: ...


class FailurePatternDetector(Protocol):
    def detect_failures(self, records: Sequence[Experience]) -> Sequence[Recommendation]: ...


class RecommendationEngine(Protocol):
    def rank_recommendations(self, proposals: Sequence[Recommendation]) -> Sequence[Recommendation]: ...


class ControlledExperimentManager(Protocol):
    def propose_experiment(self, recommendation: Recommendation, budget: Mapping[str, int]) -> Mapping: ...


class AdaptiveClient:
    """Scoped Studio client for the reference adaptive gateway."""

    def __init__(self, token: str, host: str = "adaptive"):
        self._token = token
        self.host = host

    def call(self, path: str, *, method: str = "GET", body=None):
        import json

        from .ai import outbound

        raw, _ = outbound(self.host, "/v1/adaptive" + path, method=method, token=self._token, body=body)
        return json.loads(raw) if raw else None
