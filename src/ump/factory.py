"""Provider-neutral generation and Phase 4 integration interfaces."""

from typing import Protocol

from .ports import DeploymentController


class CodeGenerationProvider(Protocol):
    def generate(self, specification: dict) -> dict[str, str]: ...


class ManagedDeploymentController(DeploymentController, Protocol):
    def start(self, deployment_id: str, *, authorization: str) -> None: ...

    def inspect(self, deployment_id: str) -> dict: ...

    def quarantine(self, deployment_id: str, *, authorization: str) -> None: ...

    def retire(self, deployment_id: str, *, authorization: str) -> None: ...

    def rollback(self, deployment_id: str, *, authorization: str) -> str: ...


class AIProvider(Protocol):
    async def propose(self, context: dict, *, budget: dict) -> dict: ...


class CapabilityPlanner(Protocol):
    async def plan(self, goal: dict, catalog: list[dict]) -> dict: ...


class SemanticCapabilityResolver(Protocol):
    async def suggest(self, request: dict, catalog: list[dict]) -> list[str]: ...


class MCPAdapter(Protocol):
    def capabilities(self) -> list[dict]: ...


class A2AAdapter(Protocol):
    async def submit(self, task: dict) -> dict: ...


class WorkflowGenerator(Protocol):
    def generate(self, plan: dict) -> dict: ...


class ContextProvider(Protocol):
    def context(self, identity: str, request_id: str) -> dict: ...


class ExecutionFeedback(Protocol):
    def record(self, execution_id: str, outcome: dict) -> None: ...
