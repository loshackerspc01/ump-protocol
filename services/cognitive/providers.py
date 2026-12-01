"""Bounded intent inference. Providers never receive document or memory content."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
import json
import os
import re
from time import monotonic
from typing import Protocol

from services.common import unique_members
from services.contracts import ContractError, SCHEMAS, check
from ump.ai import ClientError, outbound

CLASSIFIER_PROMPT = (
    "Classify the requested intent. Choose analyze_document when the user requests document analysis, "
    "extraction, normalization, classification, statistics, or a report. This includes Spanish requests. "
    "Choose clarify for unrelated or ambiguous requests. Return exactly a JSON object with the intent property."
)
SCHEMA = {key: value for key, value in SCHEMAS["cognitive-interpretation"].items() if not key.startswith("$")}
INTENT = re.compile(r"\b(anali[sz]\w*|extract\w*|extrae\w*|clasif\w*|classif\w*|"
                    r"estad[ií]stic\w*|statistic\w*|informe\w*|report\w*|summari[sz]\w*|resum\w*)\b", re.I)


class ProviderError(ValueError):
    """A provider failed its declared contract or was denied by policy."""


@dataclass(frozen=True)
class Inference:
    value: dict
    provider: str
    model: str
    version: str | None
    input_tokens: int | None
    output_tokens: int | None
    elapsed_ms: int


class Operation(StrEnum):
    STRUCTURED = "structured"
    TEXT = "text"
    TOOLS = "tools"
    EMBEDDINGS = "embeddings"
    STREAMING = "streaming"
    CANCELLATION = "cancellation"


class AIProvider(Protocol):
    name: str
    locality: str
    operations: frozenset[Operation]
    context_tokens: int

    def interpret(self, text: str, *, input_limit: int, output_limit: int) -> Inference: ...


class TextProvider(AIProvider, Protocol):
    def generate(self, text: str, *, input_limit: int, output_limit: int) -> Inference: ...


class ToolProvider(AIProvider, Protocol):
    def propose_tool(self, text: str, tools: Sequence[dict], *, input_limit: int, output_limit: int) -> Inference: ...


class EmbeddingProvider(AIProvider, Protocol):
    def embed(self, text: str, *, input_limit: int) -> Inference: ...


class StreamingProvider(AIProvider, Protocol):
    def stream(self, text: str, *, input_limit: int, output_limit: int) -> Iterator[Inference]: ...


class CancellableProvider(AIProvider, Protocol):
    def cancel(self, inference_id: str) -> bool: ...


def intent_for(text):
    return "analyze_document" if INTENT.search(text) else "clarify"


class Deterministic:
    name = "deterministic"
    locality = "local"
    operations = frozenset({Operation.STRUCTURED})
    context_tokens = 2048

    def interpret(self, text, *, input_limit, output_limit):
        return Inference({"intent": intent_for(text)}, self.name, "lexical-intent", "1", 0, 0, 0)


def parse(raw, name, model, version, counts, started, input_limit, output_limit):
    try:
        value = json.loads(raw, object_pairs_hook=unique_members)
        check("cognitive-interpretation", value)
    except (ContractError, ValueError, TypeError, RecursionError) as exc:
        raise ProviderError("model-malformed") from exc
    if any(type(count) is not int or not 0 <= count <= limit for count, limit in zip(counts, (input_limit, output_limit))):
        raise ProviderError("model-usage-outside-budget")
    return Inference(value, name, model, version, *counts, round((monotonic() - started) * 1000))


class Ollama:
    name = "ollama"
    locality = "local"
    operations = frozenset({Operation.STRUCTURED})
    context_tokens = 2048

    def __init__(self, model, digest):
        self.model = model
        self.digest = digest

    def interpret(self, text, *, input_limit, output_limit):
        started = monotonic()
        try:
            raw, _ = outbound("ollama", "/api/tags", port=11434, timeout=3)
            catalog = json.loads(raw)["models"]
            if not any(item.get("name") == self.model and item.get("digest") == self.digest for item in catalog):
                raise ProviderError("model-digest-mismatch")
            raw, _ = outbound("ollama", "/api/chat", port=11434, method="POST", timeout=30, maximum=16384, body={
                "model": self.model, "stream": False, "format": SCHEMA,
                "options": {"temperature": 0, "seed": 42, "num_ctx": input_limit, "num_predict": output_limit},
                "messages": [{"role": "system", "content": CLASSIFIER_PROMPT}, {"role": "user", "content": text}],
            })
            response = json.loads(raw)
            return parse(response["message"]["content"], self.name, self.model, self.digest,
                         (response["prompt_eval_count"], response["eval_count"]), started, input_limit, output_limit)
        except (ClientError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ProviderError("model-unavailable") from exc


class ExternalGateway:
    name = "external"
    locality = "remote"
    operations = frozenset({Operation.STRUCTURED})
    context_tokens = 2048

    def __init__(self, token):
        self.token = token

    def interpret(self, text, *, input_limit, output_limit):
        try:
            raw, _ = outbound("external-model", "/interpret", token=self.token, method="POST", timeout=25,
                              body={"text": text, "input_limit": input_limit, "output_limit": output_limit})
            reply = json.loads(raw)
            check("cognitive-interpretation", reply["value"])
            if reply["provider"] != "external":
                raise ProviderError("model-malformed")
            return Inference(**reply)
        except (ClientError, ContractError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ProviderError("model-unavailable") from exc


class Router:
    def __init__(self, providers):
        self.providers = {provider.name: provider for provider in providers}

    def pick(self, requested, privacy, *, allow_fallback, operation=Operation.STRUCTURED):
        provider = self.providers.get(requested)
        if requested == "external" and privacy != "public":
            raise ProviderError("provider-privacy")
        if provider is None:
            if allow_fallback and requested == "ollama":
                provider = self.providers["deterministic"]
            else:
                raise ProviderError("provider-unavailable")
        if provider.locality == "remote" and privacy != "public":
            raise ProviderError("provider-privacy")
        if operation not in provider.operations:
            raise ProviderError("provider-operation-unsupported")
        return provider


def configured_router():
    providers = [Deterministic()]
    if os.environ.get("UMP_OLLAMA_MODEL"):
        providers.append(Ollama(os.environ["UMP_OLLAMA_MODEL"], os.environ["UMP_OLLAMA_DIGEST"]))
    if os.environ.get("UMP_EXTERNAL_AI") == "1":
        from services.common import secret

        providers.append(ExternalGateway(secret("external/token")))
    return Router(providers)
