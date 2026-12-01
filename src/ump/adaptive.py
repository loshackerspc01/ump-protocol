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
